"""The page's shell, lib/claude_vm/control/service/page/ (docs/architecture/engine/11-control.md §16.11).

A request reaches the page only from a tailnet node that `tailscale whois --json` names for the address Serve forwards,
whose stable ID is a device's and not a tagged node's; it is served only with a session made from that node, and a POST
only with the exact Origin and Sec-Fetch-Site; every response carries the policy headers. A method is served by the
API's one dispatch, so the page meets admission's refusals in the process that refuses them. A value posted for the key
holder is handed on and kept in no row, log line or audit row, a secret only at the repeat that spends its entry's
approval. A job's events stream by hand from the follower in the
same process, a heartbeat a real event, resumed from the browser's cursor. The templates' one environment escapes every
value and refuses an undefined one, and no template puts a value where escaping for HTML does not hold. The client is
httpx's, which Starlette's test client is built on, driven on the test's own loop so that the store and the follower
run on one loop as in the service.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import html
import inspect
import json
import logging
import os
import re
import sqlite3
import urllib.parse
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from types import EllipsisType
from typing import Any

import httpx2
import jinja2
import pytest
from harness import FAKES
from hypothesis import example, given
from hypothesis import strategies as st
from test_control_approvals import BY_COMPUTER
from test_control_keys import CODE, OWN, _listening

from claude_vm.control import names
from claude_vm.control.keys import service as keys_service
from claude_vm.control.keys import store as keys_store
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, audit, credentials, holder, jobs, store
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import guard, session, stream

NOW = 1_000_000
NAME = "control.stand-in.ts.net"
ORIGIN = f"https://{NAME}"
PHONE = "100.64.0.7"
JOB = "3f9a0c1e7b2d4a58"
TAILED = "5d0b7e2a9c4f1836"
TAILSCALE = {
    "kind": "tailscale",
    "text": "alpha: sign in at https://login.tailscale.com/a/0123456789ab now",
    "data": {"page": "https://login.tailscale.com/a/0123456789ab"},
}
CANNED = "canned-L34-secret-9f2c"
ENTRIES = ("github_token", "tailscale_auth_key", "anthropic_api_key")
DEVICES = {
    "phone1": ("computer", None, "nPHONE1", None),
    "laptop1": ("computer", "SHA256:laptop1", "nLAPTOP1", None),
    "agent1": ("agent", "SHA256:agent1", None, None),
    "editor1": ("editor", "SHA256:editor1", None, None),
    "gone1": ("computer", None, "nGONE1", NOW - 10),
}
NODES = {PHONE: "nPHONE1", "100.64.0.8": "nLAPTOP1", "100.64.0.9": "nGONE1", "100.64.0.10": "nSTRANGER"}
POLICY = {key.decode(): value.decode() for key, value in guard.POLICY}
# X11's capture, every identifier masked.
TAGGED: dict[str, Any] = {
    "CapMap": None,
    "Node": {"StableID": "nTAGGED1", "Tags": ["tag:aw-exp"], "Name": "x11-resolute.<tailnet>.", "User": 0},
    "UserProfile": {"DisplayName": "Tagged Devices", "ID": 0, "LoginName": "tagged-devices"},
}
OWNED: dict[str, Any] = {
    "CapMap": None,
    "Node": {"StableID": "nPHONE1", "Name": "phone.<tailnet>.", "User": 7},
    "UserProfile": {"DisplayName": "Owner", "ID": 7, "LoginName": "owner@example.com"},
}


def _put(connection: sqlite3.Connection) -> None:
    for name, (kind, fingerprint, node, revoked) in DEVICES.items():
        key = None if fingerprint is None else f"ssh-ed25519 {name}"
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, revoked_at, enrolled_by) "
            f"VALUES (?, ?, ?, ?, ?, 0, ?, {BY_COMPUTER})",
            (name, kind, key, fingerprint, node, revoked),
        )


async def _echo(arguments: Mapping[str, object], caller: api.Caller) -> object:
    return {"device": caller.device}


class Starter:
    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        raise AssertionError("no job is started here")

    def busy(self) -> bool:
        return False

    async def alive(self, job: str) -> bool:
        return True


@dataclass
class Keys:
    put_given: list[tuple[str, str]] = field(default_factory=list)
    inputs: list[tuple[str, str, str]] = field(default_factory=list)

    async def put(self, name: str, value: str) -> None:
        if name == "tailscale_auth_key":
            raise api.Refused("secret.value")
        if name == "anthropic_api_key":
            raise RuntimeError(value)
        self.put_given.append((name, value))

    async def input(self, job: str, name: str, value: str) -> None:
        self.inputs.append((job, name, value))


@dataclass
class Shell:
    client: httpx2.AsyncClient
    store: store.Store
    keys: Keys
    asked: list[str]
    folder: Path
    page: page_app.Page
    faults: list[tuple[str, BaseException]]

    async def token(self, device: str = "phone1", node: str = "nPHONE1") -> str:
        made = await session.opened(self.store, device, node, clock=lambda: NOW)
        assert made is not None
        return made

    async def rows(self, query: str) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query).fetchall())

    async def approve(self, answer: httpx2.Response) -> None:
        """The approval answer asks, approved in the store as a passkey's assertion would."""
        query = "UPDATE approvals SET state = 'approved' WHERE id = ?"
        approval = answer.json()["error"]["data"]["approval"]
        await self.store.write(lambda connection: connection.execute(query, (approval,)))

    async def ask(self, token: str, name: str, request: str) -> httpx2.Response:
        """secret.replace asked for name under request, with no value, as the page's script asks it."""
        body = json.dumps({"name": name, "request_id": request}).encode()
        return await self.client.post(f"/call/{credentials.REPLACE}", headers=_posting(token), content=body)


async def _machines(verb: str, given: Mapping[str, object]) -> list[approvals.Machine]:
    return []


async def _untold(device: str, name: str) -> None:
    raise AssertionError("the page's spend tells the key holder of no device's put")


@contextlib.asynccontextmanager
async def _shell(
    tmp_path: Path,
    heartbeat: float = stream.HEARTBEAT,
    most: int = stream.MOST,
    keys: Callable[[store.Store], Any] = lambda opened: Keys(),
) -> AsyncIterator[Shell]:
    asked: list[str] = []
    faults: list[tuple[str, BaseException]] = []

    async def whois(address: str) -> str | None:
        asked.append(address)
        return NODES.get(address)

    async def rewrite(devices: object) -> None:
        return None

    folder = tmp_path / "jobs"
    folder.mkdir()
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_put)
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"), clock=lambda: NOW)
        made = jobs.Jobs(opened, Starter(), trail.job, folder=folder, step=0.02, clock=lambda: NOW)
        listing = approvals.Approvals(opened, trail.job, _machines, ORIGIN, lambda: NOW)
        operations = (
            made.follower(),
            api.Operation("vault", "vault", _echo),
            api.Operation("status", "status", _echo),
            credentials.operation(listing, _untold),
        )
        served = api.Api("3.1.0", operations, audit=trail.refused)
        admitted = admission.Admission(served, opened, {}, rewrite, clock=lambda: NOW)
        handed = keys(opened)
        page = page_app.Page(
            NAME,
            served,
            admitted,
            made,
            handed,
            trail.act,
            whois,
            heartbeat,
            lambda method, error: faults.append((method, error)),
            stream.Streams(most),
            ready=credentials.ready(listing),
        )
        transport = httpx2.ASGITransport(app=page_app.application(page))
        headers = {"x-forwarded-for": PHONE, "x-forwarded-host": NAME}
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost", headers=headers) as client:
            yield Shell(client, opened, handed, asked, folder, page, faults)
        await trail.aclose()


def _posting(token: str, **more: str) -> dict[str, str]:
    return {
        "origin": ORIGIN,
        "sec-fetch-site": "same-origin",
        "content-type": page_app.JSON,
        "cookie": f"{session.COOKIE}={token}",
        **more,
    }


def test_whois_admits_a_person_s_node_by_its_stable_id_and_refuses_a_tagged_or_odd_answer() -> None:
    def changed(base: dict[str, Any], part: str, **values: object) -> bytes:
        return json.dumps({**base, part: {**base[part], **values}}).encode()

    answers = {
        json.dumps(OWNED).encode(): "nPHONE1",
        json.dumps(TAGGED).encode(): None,
        changed(OWNED, "Node", Tags=["tag:aw"]): None,
        changed(OWNED, "UserProfile", LoginName="tagged-devices"): None,
        changed(OWNED, "UserProfile", LoginName=""): None,
        changed(OWNED, "Node", StableID="n/../1"): None,
        changed(OWNED, "Node", StableID=7): None,
        json.dumps({"Node": OWNED["Node"]}).encode(): None,
        b"[]": None,
        b"peer not found": None,
    }
    assert {said: guard.node_of(said) for said in answers} == answers


def test_only_a_clear_answer_of_whois_is_kept() -> None:
    owned, tagged = json.dumps(OWNED).encode(), json.dumps(TAGGED).encode()
    answers = {
        (0, owned, b""): ("nPHONE1",),
        (0, tagged, b""): (None,),
        (1, b"", b"peer not found\n"): (None,),
        (1, b"", b"failed to connect to local tailscaled; it doesn't appear to be running\n"): None,
        (0, b"peer not found", b""): None,
        (0, b"{}", b""): None,
        (2, owned, b""): None,
        (-9, b"", b""): None,
    }
    assert {said: guard.heard(*said) for said in answers} == answers


@pytest.mark.anyio
async def test_whois_keeps_each_clear_answer_its_life_and_asks_again_after_any_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [0.0]
    heard: dict[str, list[tuple[str | None] | None]] = {"a": [("nA",), ("nA2",)], "b": [None, (None,)]}
    asked: list[str] = []

    async def asking(address: str) -> tuple[str | None] | None:
        asked.append(address)
        return heard[address].pop(0)

    whois = guard.Whois(clock=lambda: clock[0])
    monkeypatch.setattr(whois, "_asked", asking)
    said = [await whois("a"), await whois("a"), await whois("b"), await whois("b"), await whois("b")]
    clock[0] = guard.LIFE
    said.append(await whois("a"))
    assert said == ["nA", "nA", None, None, None, "nA2"]
    assert asked == ["a", "b", "b", "a"]


@pytest.mark.anyio
async def test_the_stand_in_whois_names_a_person_s_node_and_refuses_a_tagged_or_unknown_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "ts"
    (state / "whois").mkdir(parents=True)
    (state / "whois" / PHONE).write_text("nPHONE1\nowner@example.com\n")
    (state / "whois" / "100.64.0.8").write_text("nTAGGED1\ntag:aw-exp\n")
    monkeypatch.setenv("TS_FAKE_DIR", str(state))
    whois = guard.Whois(("/bin/sh", str(FAKES / "fake_tailscale.sh")))
    said = [await whois(address) for address in (PHONE, "100.64.0.8", "100.64.0.11", PHONE, "100.64.0.11")]
    assert said == ["nPHONE1", None, None, "nPHONE1", None]
    calls = (state / "calls.log").read_text().splitlines()
    assert calls == [f"whois --json {address}" for address in (PHONE, "100.64.0.8", "100.64.0.11")]


@pytest.mark.anyio
async def test_the_guard_admits_only_a_device_s_node_forwarded_for_the_control_vm_and_every_answer_has_the_policy(
    tmp_path: Path,
) -> None:
    refused = {
        "no forwarded address": {"x-forwarded-for": ""},
        "an address of no form": {"x-forwarded-for": "100.64.0.7, 10.0.0.1"},
        "another host": {"x-forwarded-host": "other.stand-in.ts.net"},
        "no node": {"x-forwarded-for": "100.64.0.99"},
        "a node no device is": {"x-forwarded-for": "100.64.0.10"},
        "a revoked device's node": {"x-forwarded-for": "100.64.0.9"},
    }
    async with _shell(tmp_path) as shell:
        answers = {why: await shell.client.post("/call/hello", headers=headers) for why, headers in refused.items()}
        admitted = await shell.client.post("/call/hello", headers=_posting(await shell.token()), content=b"{}")
        unsigned = await shell.client.post("/call/hello", headers=_posting("x" * 43), content=b"{}")
    assert {why: (answer.status_code, answer.text) for why, answer in answers.items()} == dict.fromkeys(
        refused, (403, "Not admitted.\n")
    )
    assert shell.asked == ["100.64.0.99", "100.64.0.10", "100.64.0.9", PHONE, PHONE]
    assert admitted.status_code == 200 and admitted.json()["result"]["release"] == "3.1.0"
    assert unsigned.status_code == 401
    for answer in (*answers.values(), admitted, unsigned):
        assert {key: answer.headers.get(key) for key in POLICY} == POLICY


@pytest.mark.anyio
async def test_a_session_is_its_device_s_from_the_node_it_was_made_from_for_twelve_hours(tmp_path: Path) -> None:
    async with _shell(tmp_path) as shell:
        token = await shell.token()
        assert await session.opened(shell.store, "phone1", "nLAPTOP1") is None
        assert await session.opened(shell.store, "gone1", "nGONE1") is None
        assert await session.opened(shell.store, "agent1", "nPHONE1") is None
        callers = {
            "its node": await shell.page.admission.page(session.digest(token) or b"", "nPHONE1"),
            "another node": await shell.page.admission.page(session.digest(token) or b"", "nLAPTOP1"),
        }
        moved = await shell.client.post(
            "/call/hello", headers=_posting(token, **{"x-forwarded-for": "100.64.0.8"}), content=b"{}"
        )
        expires = await shell.rows("SELECT expires_at - created_at, node FROM sessions")
        await session.closed(shell.store, token)
        closed = await shell.client.post("/call/hello", headers=_posting(token), content=b"{}")
    assert {why: None if caller is None else caller.device for why, caller in callers.items()} == {
        "its node": "phone1",
        "another node": None,
    }
    assert moved.status_code == 401 and closed.status_code == 401
    assert expires == [(session.LIFE, "nPHONE1")]
    assert session.cookie(token) == f"__Host-aw={token}; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200"
    assert session.digest("short") is None


@pytest.mark.anyio
async def test_a_post_needs_the_exact_origin_and_sec_fetch_site_and_its_own_content_type(tmp_path: Path) -> None:
    headers: dict[str, dict[str, str | None]] = {
        "no origin": {"origin": None},
        "a null origin": {"origin": "null"},
        "an empty origin": {"origin": ""},
        "a port": {"origin": f"{ORIGIN}:443"},
        "a slash": {"origin": f"{ORIGIN}/"},
        "plain http": {"origin": f"http://{NAME}"},
        "upper case": {"origin": ORIGIN.upper()},
        "cross-site": {"sec-fetch-site": "cross-site"},
        "same-site": {"sec-fetch-site": "same-site"},
        "none": {"sec-fetch-site": "none"},
        "a form's type": {"content-type": "application/x-www-form-urlencoded"},
    }
    async with _shell(tmp_path) as shell:
        token = await shell.token()
        base = _posting(token, **{"content-type": "application/json"})
        sent = {
            why: {key: value for key, value in {**base, **given}.items() if value is not None}
            for why, given in headers.items()
        }
        statuses = {
            why: (await shell.client.post("/call/hello", headers=each, content=b"{}")).status_code
            for why, each in sent.items()
        }
        got = await shell.client.get("/call/hello", headers=base)
    assert statuses == {**dict.fromkeys(headers, 403), "a form's type": 415}
    assert got.status_code == 405


@pytest.mark.anyio
async def test_every_method_the_page_asks_is_the_api_s_one_dispatch_with_its_refusals_and_their_audit(
    tmp_path: Path,
) -> None:
    async with _shell(tmp_path) as shell:
        headers = _posting(await shell.token(), **{"content-type": "application/json"})
        replies = {
            method: (await shell.client.post(f"/call/{method}", headers=headers, content=body)).json()
            for method, body in {
                "status": b"{}",
                "vault": b"{}",
                "nothing.such": b"{}",
                "hello": b'{"a": 1, "a": 2}',
            }.items()
        }
        rows = await shell.rows("SELECT operation, outcome FROM audit")
    assert replies["status"] == {"result": {"device": "phone1"}}
    assert replies["vault"]["error"]["data"]["code"] == "method.not_admitted"
    assert replies["nothing.such"]["error"]["data"]["code"] == "method.unknown"
    assert replies["hello"]["error"]["data"]["code"] == "request.invalid"
    assert rows == [("vault", "method.not_admitted")]


@pytest.mark.anyio
async def test_a_secret_posted_goes_to_the_key_holder_alone_and_into_no_row_log_line_or_audit_row(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L21j: a secret posted to /secret is put only at the repeat that spends the approval secret.replace asked
    for its entry with no value; posted before it is approved (making none), again after, of another kind (spending
    nothing), under a name no fleet secret has, or where the spend is refused after all, nothing is put; the spend's
    row names the entry; refusals and a failure are said in the API's error shape; the value is in no row or log."""
    caplog.set_level(logging.DEBUG)
    form = {"content-type": page_app.FORM}
    async with _shell(tmp_path) as shell:
        token = await shell.token()
        headers = _posting(token, **form)

        async def post(path: str, body: str) -> httpx2.Response:
            return await shell.client.post(path, headers=headers, content=body)

        def put(name: str, request: str, value: str = CANNED) -> str:
            return f"name={name}&value={value}&request_id={request * 32}"

        unasked = await post("/secret", put("github_token", "9"))
        made = await shell.rows("SELECT request_id FROM approvals")
        asks = [*ENTRIES, "github_token", "github_token"]
        early = [await shell.ask(token, name, number * 32) for number, name in zip("01267", asks, strict=True)]
        for asked in early[:3] + early[4:]:
            await shell.approve(asked)
        answers = [
            unasked,
            await post("/secret", put("github_token", "6")),
            await post("/secret", put("github_token", "0")),
            await post("/secret", put("github_token", "0")),
            await post("/secret", put("tailscale_auth_key", "1")),
            await post("/secret", put("anthropic_api_key", "2")),
            await post("/secret", put("unknown_name", "3")),
            await post("/secret", put("github_token", "7", "two+words")),
            await post("/input", f"job_id={JOB}&name=code&value={CANNED}"),
            await post("/secret", f"{put('github_token', '4')}&value=again"),
            await post("/secret", f"name=github_token&value={CANNED}"),
            await post("/secret", put("github_token", "4", "")),
        ]
        rows = await shell.rows("SELECT operation, subject, outcome FROM audit ORDER BY seq")
        kept = await shell.rows(f"SELECT state FROM approvals WHERE request_id = '{'7' * 32}'")
        dumped = await shell.store.read(lambda connection: "\n".join(connection.iterdump()))

        async def raced(*given: object) -> bool:
            return True

        monkeypatch.setattr(approvals.Approvals, "ready", raced)
        unspent = await post("/secret", put("github_token", "8"))
    assert made == [] and kept == [("approved",)]
    assert unspent.json()["error"]["data"]["code"] == approvals.REQUIRED
    assert [asked.json()["error"]["data"]["code"] for asked in early] == [approvals.REQUIRED] * 5
    assert [answer.status_code for answer in answers] == [200] * 9 + [400] * 3
    assert [answer.json() for answer in answers[:9]] == [
        {"error": page_app.refusal("secret.unapproved")},
        {"error": page_app.refusal("secret.unapproved")},
        {"result": {}},
        {"error": page_app.refusal("secret.unapproved")},
        {"error": page_app.refusal("secret.value")},
        {"error": shell.page.api.error("internal")},
        {"error": page_app.refusal("secret.unknown")},
        {"error": page_app.refusal("secret.value")},
        {"result": {}},
    ]
    unknown = keys_service.ERRORS["secret.unknown"]
    assert page_app.refusal("secret.unknown") == {
        "code": unknown.number,
        "message": unknown.message,
        "data": {"code": "secret.unknown"},
    }
    assert page_app.refusal("nothing.such") == shell.page.api.error("internal")
    assert shell.keys.put_given == [("github_token", CANNED)]
    assert shell.keys.inputs == [(JOB, "code", CANNED)]
    assert [(method, type(error).__name__) for method, error in shell.faults] == [("secret.put", "RuntimeError")]
    assert [row for row in rows if row[0] != credentials.REPLACE] == [
        ("secret.put", None, "secret.unapproved"),
        ("secret.put", None, "secret.unapproved"),
        ("secret.put", "github_token", "admitted"),
        ("secret.put", None, "secret.unapproved"),
        ("secret.put", None, "secret.value"),
        ("secret.put", None, "internal"),
        ("secret.put", None, "secret.unknown"),
        ("secret.put", None, "secret.value"),
        ("input.put", "code", "admitted"),
    ]
    assert [row for row in rows if row[0] == credentials.REPLACE] == [
        *[(credentials.REPLACE, None, approvals.REQUIRED)] * 5,
        (credentials.REPLACE, "github_token", "admitted"),
        (credentials.REPLACE, "tailscale_auth_key", "admitted"),
        (credentials.REPLACE, "anthropic_api_key", "admitted"),
    ]
    printed = capfd.readouterr()
    assert CANNED not in dumped
    assert CANNED not in printed.out + printed.err + caplog.text
    assert CANNED.encode() not in (tmp_path / "store.sqlite").read_bytes()


@pytest.mark.anyio
async def test_the_page_puts_no_secret_the_key_holder_keeps_for_itself_and_audits_each_refusal_never_its_value(
    tmp_path: Path,
) -> None:
    """Card L21i: the service's side of a real key holder puts a secret of the vault's list for the whole fleet alone,
    and /secret reaches it only for such a secret, once its approval is spent (card L21j); the service's removal (the
    setup's road) neither, and the page's audit row and the key holder's own line each say the refusal, never the
    value."""
    folder = tmp_path / "keys"
    kept = keys_service.Holder({os.getuid(): Role.SERVICE}, folder)
    kept.store = keys_store.Store.create(folder, {})
    posted = {**OWN, "github_token": CODE}
    async with _listening(kept) as path, _shell(tmp_path, keys=lambda opened: holder.Holder(opened, path)) as shell:
        token = await shell.token()
        headers = _posting(token, **{"content-type": page_app.FORM})
        await shell.approve(await shell.ask(token, "github_token", "1" * 32))
        answers = {}
        for name, value in posted.items():
            body = urllib.parse.urlencode({"name": name, "value": value, "request_id": "1" * 32})
            answers[name] = (await shell.client.post("/secret", headers=headers, content=body)).json()
        put, removed = [], []
        for name, value in OWN.items():
            with pytest.raises(api.Refused) as refused:
                await shell.keys.put(name, value)
            put.append(refused.value.code)
        for name in OWN:
            with pytest.raises(api.Refused) as refused:
                await shell.keys.remove(name)
            removed.append(refused.value.code)
        rows = await shell.rows("SELECT operation, subject, outcome FROM audit WHERE operation = 'secret.put'")
    refusal = {"error": page_app.refusal("secret.unknown")}
    assert answers == {**dict.fromkeys(OWN, refusal), "github_token": {"result": {}}}
    assert put == removed == ["secret.device"] * len(OWN) and shell.faults == []
    assert rows == [*[("secret.put", None, "secret.unknown")] * len(OWN), ("secret.put", "github_token", "admitted")]
    assert kept.store.names() == {"github_token": 1}
    lines = [json.loads(line) for line in (folder / keys_service.LOG).read_text().splitlines()]
    said = [(line["role"], line["device"], line["verb"], line["name"], line.get("refused")) for line in lines]
    assert said == [
        ("service", None, "secret.put", "github_token", None),
        *[("service", None, "secret.put", name, "secret.device") for name in OWN],
        *[("service", None, "secret.remove", name, "secret.device") for name in OWN],
    ]
    written = (folder / keys_service.LOG).read_text() + json.dumps(rows)
    assert [value for value in posted.values() if value in written] == []


@pytest.mark.anyio
async def test_a_value_is_handed_on_only_for_a_kind_the_key_holder_lets_post_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 495's M1 (P2): a node is a computer's alone, by the store's rule; were an agent's or an editor's session
    ever made, the page hands on only what the key holder's own table gives that kind."""
    async with _shell(tmp_path) as shell:
        headers = _posting(await shell.token(), **{"content-type": page_app.FORM})
        body = f"name=github_token&value=v&request_id={'5' * 32}"
        await shell.approve(await shell.ask(await shell.token(), "github_token", "5" * 32))
        admitted = shell.page.admission
        page = admitted.page
        said = {}
        for device in ("phone1", "agent1", "editor1"):

            async def as_device(digest: bytes, node: str, device: str = device) -> api.Caller | None:
                caller = await page(digest, node)
                return None if caller is None else dataclasses.replace(caller, device=device)

            monkeypatch.setattr(admitted, "page", as_device)
            posts = {"/secret": body, "/input": f"job_id={JOB}&name=code&value=v"}
            said[device] = [
                (await shell.client.post(path, headers=headers, content=body)).status_code
                for path, body in posts.items()
            ]
    assert said == {"phone1": [200, 200], "agent1": [403, 200], "editor1": [403, 403]}
    assert shell.keys.put_given == [("github_token", "v")]
    assert shell.keys.inputs == [(JOB, "code", "v"), (JOB, "code", "v")]


@pytest.mark.anyio
async def test_a_session_is_no_one_s_once_its_device_is_another_node(tmp_path: Path) -> None:
    """Review 495's M3: phone1's session was made from nPHONE1; once phone1 is another node and nPHONE1 a new
    device's, a request from nPHONE1 with that session is refused, never served as phone1's."""
    async with _shell(tmp_path) as shell:
        token = await shell.token()

        def moved(connection: sqlite3.Connection) -> None:
            connection.execute("UPDATE devices SET node = 'nPHONE9' WHERE name = 'phone1'")
            connection.execute(
                "INSERT INTO devices (name, kind, node, added_at) VALUES ('phone2', 'computer', 'nPHONE1', 0)"
            )

        await shell.store.write(moved)
        caller = await shell.page.admission.page(session.digest(token) or b"", "nPHONE1")
        answer = await shell.client.post("/call/hello", headers=_posting(token), content=b"{}")
    assert caller is None
    assert answer.status_code == 401


def _events(*events: dict[str, object]) -> bytes:
    return b"".join(json.dumps(event).encode() + b"\n" for event in events)


def _frames(body: str) -> list[tuple[str | None, str, object]]:
    found = []
    for block in body.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in fields:
            found.append((fields.get("id"), fields["event"], json.loads(fields["data"])))
    return found


@pytest.mark.anyio
async def test_a_job_s_events_stream_from_the_cursor_with_heartbeats_until_its_end(tmp_path: Path) -> None:
    """The stream from a cursor to the job's end; a Tailscale start's page streamed whole to the computer's own page
    whose start it is alone (card B6's D1), struck for every other device's (jobs._whole)."""
    async with _shell(tmp_path, heartbeat=0.05) as shell:
        await shell.store.write(
            lambda connection: connection.execute(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) "
                "VALUES (?, 'status', 'running', 'r1', '{}', 0)",
                (JOB,),
            )
        )
        (shell.folder / JOB).mkdir()
        events = shell.folder / JOB / jobs.EVENTS
        events.write_bytes(_events({"seq": 1, "kind": "a"}, {"seq": 2, "kind": "<b>"}))
        headers = {"cookie": f"{session.COOKIE}={await shell.token()}"}

        async def later() -> None:
            await asyncio.sleep(0.3)
            with events.open("ab") as appended:
                appended.write(_events({"seq": 3, "kind": "c"}))
            await shell.store.write(lambda c: c.execute("UPDATE jobs SET state = 'succeeded' WHERE id = ?", (JOB,)))

        ending = asyncio.create_task(later())
        streamed = await shell.client.get(f"/jobs/{JOB}/events?after=1", headers=headers)
        await ending
        resumed = await shell.client.get(f"/jobs/{JOB}/events?after=0", headers={**headers, "last-event-id": "2"})
        statuses = {
            path: (await shell.client.get(path, headers=headers)).status_code
            for path in (f"/jobs/{JOB}/events?after=x", "/jobs/0000000000000000/events", "/jobs/x/events")
        }
        unsigned = await shell.client.get(f"/jobs/{JOB}/events")
        laptop = api.Caller(frozenset(), None, Role.SERVICE, "laptop1")
        admit = functools.partial(jobs._admit, shell.page.jobs.audit, TAILED, names.START_TAILSCALE, "{}", "r2", {})
        await shell.store.write(functools.partial(admit, laptop, NOW))
        (shell.folder / TAILED).mkdir()
        (shell.folder / TAILED / jobs.EVENTS).write_bytes(_events({"seq": 1, **TAILSCALE}))
        await shell.store.write(lambda c: c.execute("UPDATE jobs SET state = 'succeeded' WHERE id = ?", (TAILED,)))
        token = await shell.token("laptop1", "nLAPTOP1")
        own = {"cookie": f"{session.COOKIE}={token}", "x-forwarded-for": "100.64.0.8"}
        tailed = {
            device: [frame[2] for frame in _frames(answer.text) if frame[1] == "event"]
            for device, answer in (
                ("laptop1", await shell.client.get(f"/jobs/{TAILED}/events", headers=own)),
                ("phone1", await shell.client.get(f"/jobs/{TAILED}/events", headers=headers)),
            )
        }
    frames = _frames(streamed.text)
    said = [frame for frame in frames if frame[1] != stream.BEAT]
    assert streamed.headers["content-type"].startswith(page_app.EVENTS)
    assert streamed.text.startswith(f"retry: {stream.RETRY}\n\n")
    assert said == [
        ("2", "event", {"kind": "<b>"}),
        ("3", "event", {"kind": "c"}),
        (None, "end", {"state": "succeeded"}),
    ]
    assert (None, stream.BEAT, {}) in frames
    assert [frame for frame in _frames(resumed.text) if frame[1] != stream.BEAT] == said[-2:]
    assert statuses == {
        f"/jobs/{JOB}/events?after=x": 400,
        "/jobs/0000000000000000/events": 404,
        "/jobs/x/events": 404,
    }
    assert unsigned.status_code == 401
    struck = {"kind": "tailscale", "text": f"alpha: sign in at {jobs.WITHHELD} now", "data": {}}
    assert tailed == {"laptop1": [TAILSCALE], "phone1": [struck]}


async def _job(shell: Shell) -> Path:
    await shell.store.write(
        lambda connection: connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) "
            "VALUES (?, 'status', 'running', 'r1', '{}', 0)",
            (JOB,),
        )
    )
    (shell.folder / JOB).mkdir()
    events = shell.folder / JOB / jobs.EVENTS
    events.write_bytes(b"")
    return events


async def _until(held: Callable[[], bool], most: float = 2.0) -> None:
    for _ in range(int(most / 0.01)):
        if held():
            return
        await asyncio.sleep(0.01)


async def _ended(shell: Shell, events: Path) -> None:
    events.write_bytes(_events({"seq": 1, "kind": "after"}))
    await shell.store.write(lambda c: c.execute("UPDATE jobs SET state = 'succeeded' WHERE id = ?", (JOB,)))


@pytest.mark.anyio
async def test_a_stream_ends_at_once_when_its_device_is_revoked(tmp_path: Path) -> None:
    """Review 495's M2 (P1): a revoke closes the device's open streams as it closes its bridge connections, so no
    event written after it is sent; the heartbeat is a minute, so only the revoke can end the stream here."""
    async with _shell(tmp_path, heartbeat=60) as shell:
        events = await _job(shell)
        headers = {"cookie": f"{session.COOKIE}={await shell.token()}"}

        async def later() -> None:
            await _until(lambda: shell.page.streams.held("phone1") == 1)
            assert await shell.page.admission.revoke("phone1")
            await _until(lambda: shell.page.streams.held("phone1") == 0)
            await _ended(shell, events)

        ending = asyncio.create_task(later())
        streamed = await shell.client.get(f"/jobs/{JOB}/events", headers=headers)
        await ending
        again = await shell.client.get(f"/jobs/{JOB}/events", headers=headers)
    assert streamed.text == f"retry: {stream.RETRY}\n\n"
    assert again.status_code == 403


@pytest.mark.anyio
async def test_a_stream_ends_at_the_heartbeat_after_its_session_expires(tmp_path: Path) -> None:
    """Review 495's M2: the stream asks for its session again at each heartbeat and ends, with no end of the job's,
    once the session no longer admits it; the browser's next request is refused."""
    async with _shell(tmp_path, heartbeat=0.05) as shell:
        events = await _job(shell)
        headers = {"cookie": f"{session.COOKIE}={await shell.token()}"}

        async def later() -> None:
            await _until(lambda: shell.page.streams.held("phone1") == 1)
            shell.page.admission.clock = lambda: NOW + session.LIFE
            await _until(lambda: shell.page.streams.held("phone1") == 0)
            await _ended(shell, events)

        ending = asyncio.create_task(later())
        streamed = await shell.client.get(f"/jobs/{JOB}/events", headers=headers)
        await ending
        again = await shell.client.get(f"/jobs/{JOB}/events", headers=headers)
    assert [frame for frame in _frames(streamed.text) if frame[1] != stream.BEAT] == []
    assert again.status_code == 401


@pytest.mark.anyio
async def test_a_device_holds_at_most_its_streams_and_another_device_is_not_shut_out(tmp_path: Path) -> None:
    """Review 495's L5: past its cap a device's next stream is refused by the page, behind the guard and with the
    policy headers, before uvicorn's own limit for every device is reached."""
    async with _shell(tmp_path, most=1) as shell:
        events = await _job(shell)
        await _ended(shell, events)
        held = shell.page.streams.open("phone1")
        assert held is not None
        busy = await shell.client.get(
            f"/jobs/{JOB}/events", headers={"cookie": f"{session.COOKIE}={await shell.token()}"}
        )
        laptop = {
            "cookie": f"{session.COOKIE}={await shell.token('laptop1', 'nLAPTOP1')}",
            "x-forwarded-for": "100.64.0.8",
        }
        other = await shell.client.get(f"/jobs/{JOB}/events", headers=laptop)
        shell.page.streams.left("phone1", held)
        after = await shell.client.get(
            f"/jobs/{JOB}/events", headers={"cookie": f"{session.COOKIE}={await shell.token()}"}
        )
    assert (busy.status_code, busy.text) == (429, "Refused.\n")
    assert {key: busy.headers.get(key) for key in POLICY} == POLICY
    ended = [("1", "event", {"kind": "after"}), (None, "end", {"state": "succeeded"})]
    assert [frame for frame in _frames(other.text) if frame[1] != stream.BEAT] == ended
    assert [frame for frame in _frames(after.text) if frame[1] != stream.BEAT] == ended
    assert shell.page.streams.held("phone1") == shell.page.streams.held("laptop1") == 0


def test_the_cursor_is_the_browser_s_header_before_the_query_and_a_whole_number() -> None:
    cases = {(None, None): 0, ("4", None): 4, ("4", "9"): 9, (None, "-1"): None, ("1e3", None): None, ("", None): None}
    assert {given: stream.cursor(*given) for given in cases} == cases
    assert stream.frame("hb", {}) == b"event: hb\ndata: {}\n\n"


def test_the_one_environment_escapes_every_value_and_refuses_an_undefined_one(tmp_path: Path) -> None:
    (tmp_path / "plain.txt").write_text("{{ said }}")
    env = page_app.environment()
    assert env.autoescape is True and env.undefined is jinja2.StrictUndefined
    rendered = env.get_template("base.html").render(title="<script>alert(1)</script>", ceremony="signin", theme="auto")
    assert "<script>alert" not in rendered and "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert page_app.environment(tmp_path).get_template("plain.txt").render(said="<b>") == "&lt;b&gt;"
    with pytest.raises(jinja2.UndefinedError):
        env.get_template("base.html").render()


# The path makers the scan admits whole in a URL attribute: what environment() adds to Jinja's own globals.
MAKERS = sorted(set(page_app.environment().globals) - set(jinja2.Environment().globals))
MADE = re.compile(r"/[A-Za-z0-9._~%/-]*(?:\?[A-Za-z0-9._~%=&+-]*)?|#[a-z0-9-]+")
ARGUMENT = st.one_of(
    st.sampled_from(["pve", "alpha", "dev-2.lab", "3f9a0c1e7b2d4a58", "c" * 32, "logs", "settings.set", "fleet"]),
    st.from_regex(r"[a-z0-9][a-z0-9.-]{0,20}", fullmatch=True),
    st.text(max_size=24),
    st.none() | st.integers(),
)
# A maker, its arguments, and what it makes of them: a path, None where it refuses them, or ... where only the
# invariant says.
CALLS = st.sampled_from(MAKERS).flatmap(
    lambda name: st.tuples(
        st.just(name),
        st.tuples(*[ARGUMENT] * len(inspect.signature(page_app.environment().globals[name]).parameters)),
        st.just(...),
    )
)


@given(drawn=CALLS)
@example(drawn=("machine_path", ("pve", "dev-2.lab"), "/vm/pve/dev-2.lab"))
@example(drawn=("machine_path", ("pve", "a/../b"), None))
@example(drawn=("machine_path", ("pve", "javascript:go()"), None))
@example(drawn=("machine_path", ("PVE", "alpha"), None))
@example(drawn=("machine_path", ("pve", None), None))
@example(drawn=("delete_path", ("dev-2.lab", "pve"), "/delete?names=dev-2.lab&host=pve"))
@example(drawn=("delete_path", ("alpha,beta", "pve"), None))
@example(drawn=("run_path", ("3f9a0c1e7b2d4a58",), "/runs/3f9a0c1e7b2d4a58"))
@example(drawn=("run_path", ("3F9A0C1E7B2D4A58",), None))
@example(drawn=("run_path", ("../3f9a0c1e7b2d4a5",), None))
@example(drawn=("run_path", ("javascript:go()",), None))
@example(drawn=("run_path", (None,), None))
@example(drawn=("runs_path", ("all", ""), "/runs"))
@example(drawn=("runs_path", ("running", ""), "/runs?show=running"))
@example(drawn=("runs_path", ("failed", ""), "/runs?show=failed"))
@example(drawn=("runs_path", ("mine", ""), "/runs?show=mine"))
@example(drawn=("runs_path", ("all", "pve"), "/runs?host=pve"))
@example(drawn=("runs_path", ("running", "pve"), "/runs?show=running&host=pve"))
@example(drawn=("runs_path", ("live", ""), None))
@example(drawn=("runs_path", (None, ""), None))
@example(drawn=("runs_path", ("all", "PVE"), None))
@example(drawn=("runs_path", ("all", "pve&show=x"), None))
@example(drawn=("runs_path", ("all", None), None))
@example(drawn=("approval_path", ("c" * 32,), "/approvals/" + "c" * 32))
@example(drawn=("approval_path", ("C" * 32,), None))
@example(drawn=("approval_path", ("../" + "c" * 29,), None))
@example(drawn=("approval_path", (None,), None))
@example(drawn=("refuse_path", ("c" * 32,), "/approvals/" + "c" * 32 + "/refuse"))
@example(drawn=("refuse_path", ("c" * 31 + "/",), None))
@example(drawn=("refuse_path", (None,), None))
@example(drawn=("operation_path", ("logs",), "/operations/logs"))
@example(drawn=("operation_path", ("settings.set",), "/settings"))
@example(drawn=("operation_path", ("../logs",), None))
@example(drawn=("operation_path", ("javascript:go()",), None))
@example(drawn=("operation_path", ("Logs",), None))
@example(drawn=("operation_path", (None,), None))
@example(drawn=("icon_href", ("fleet",), "#i-fleet"))
@example(drawn=("icon_href", ("trash",), None))
@example(drawn=("icon_href", ("../x",), None))
@example(drawn=("icon_href", ("javascript:go()",), None))
@example(drawn=("icon_href", (None,), None))
@example(drawn=("settings_path", ("vm_cores",), "/settings?q=vm_cores"))
@example(drawn=("settings_path", ("claude_code_settings",), None))
@example(drawn=("settings_path", ("no_such_setting",), None))
@example(drawn=("settings_path", ("../x",), None))
@example(drawn=("settings_path", (None,), None))
@example(drawn=("group_href", ("proxmox_vm",), "#group-proxmox-vm"))
@example(drawn=("group_href", ("deleting",), None))
@example(drawn=("group_href", ("../x",), None))
@example(drawn=("group_href", (None,), None))
@example(drawn=("fleet_path", ("pve",), "/?host=pve"))
@example(drawn=("fleet_path", ("pve&show=x",), None))
@example(drawn=("fleet_path", (None,), "/"))
def test_every_maker_the_environment_holds_makes_a_path_of_the_page_s_own_or_refuses_with_value_error(
    drawn: tuple[str, tuple[object, ...], str | None | EllipsisType],
) -> None:
    """Each maker environment() adds, called by a template: its arguments made one path of the page's own or a
    fragment of its own, escaped as any value, with no dot segment and no other origin; anything else refused
    with ValueError, never another error and never a path."""
    maker, arguments, made = drawn
    env = page_app.environment()
    called = env.from_string("{{ " + maker + "(*arguments) }}")
    try:
        rendered = called.render(arguments=arguments)
    except ValueError:
        assert made is None or made is ..., drawn
        return
    path = html.unescape(rendered)
    assert made is ... or path == made, (drawn, path)
    assert MADE.fullmatch(path) is not None and not path.startswith("//"), (drawn, path)
    assert not {".", ".."} & set(urllib.parse.urlsplit(path).path.split("/")), (drawn, path)


EXPRESSION = re.compile(r"\{\{|\{%")
UNSAFE = re.compile(r"\|\s*safe\b|\bautoescape\s+false\b|\bMarkup\b")
PATHED = re.compile(r"\{\{ *(?:" + "|".join(map(re.escape, MAKERS)) + r")\([\w., ]*\) *\}\}")
URL_ATTRIBUTES = frozenset(
    {"href", "src", "action", "formaction", "srcset", "poster", "data", "cite", "background", "manifest", "ping"}
)


class _Scan(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.found: list[str] = []
        self.raw: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            url = name in URL_ATTRIBUTES or name.endswith(":href") or (tag == "meta" and name == "content")
            held = url and value is not None and PATHED.fullmatch(value) is not None
            if value and EXPRESSION.search(value) and (url or name == "style" or name.startswith("on")) and not held:
                self.found.append(f"<{tag} {name}>")
        if tag in ("script", "style"):
            self.raw = tag

    def handle_endtag(self, tag: str) -> None:
        if tag == self.raw:
            self.raw = None

    def handle_data(self, data: str) -> None:
        if self.raw is not None and EXPRESSION.search(data):
            self.found.append(f"<{self.raw}>")


def scanned(text: str) -> list[str]:
    """Where a template puts a value that escaping for HTML does not hold: |safe or autoescape off anywhere, or a
    value inside a script, a style, a style or event attribute, or an attribute that is a URL, but a path of the page's
    own, or a fragment of its own, that one of the environment's makers (MAKERS) makes whole."""
    scan = _Scan()
    scan.feed(text)
    scan.close()
    return [*(["unescaped"] if UNSAFE.search(text) else []), *scan.found]


def test_no_template_marks_a_value_safe_or_puts_one_in_a_script_style_or_url_position() -> None:
    env = page_app.environment()
    assert env.loader is not None
    folder = page_app.TEMPLATES
    files = sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())
    assert sorted(env.list_templates()) == files
    sources = {name: env.loader.get_source(env, name)[0] for name in env.list_templates()}
    assert {name: scanned(text) for name, text in sources.items()} == dict.fromkeys(sources, [])
    bad = {
        "{{ said|safe }}": ["unescaped"],
        "{{ said | safe }}": ["unescaped"],
        "{% autoescape false %}{{ said }}{% endautoescape %}": ["unescaped"],
        '<script>let said = "{{ said }}";</script>': ["<script>"],
        "<style>p { color: {{ said }} }</style>": ["<style>"],
        '<a href="{{ said }}">a</a>': ["<a href>"],
        '<img src="/x/{{ said }}">': ["<img src>"],
        '<form action="{{ said }}"></form>': ["<form action>"],
        '<p style="width: {{ said }}">a</p>': ["<p style>"],
        '<p onclick="go({{ said }})">a</p>': ["<p onclick>"],
        '<meta http-equiv="refresh" content="0;url={{ said }}">': ["<meta content>"],
        '<p title="{{ said }}">{{ said }}</p>': [],
        '<a href="{{ machine_path(m.host, m.name) }}">a</a>': [],
        '<a href="/vm/{{ said }}">a</a>': ["<a href>"],
        '<a href="{{ machine_path(m.host, m.name) }}?go={{ said }}">a</a>': ["<a href>"],
        '<a href="{{ machine_path(m.host, m.name)|lower }}">a</a>': ["<a href>"],
        '<a href="{{ run_path(run.id) }}">a</a>': [],
        '<a href="/runs/{{ run.id }}">a</a>': ["<a href>"],
        '<a href="{{ run_path(run.id) }}/signins?x={{ said }}">a</a>': ["<a href>"],
        '<a href="{{ approval_path(form.approval) }}">a</a>': [],
        '<a href="/approvals/{{ form.approval }}">a</a>': ["<a href>"],
        '<a href="{{ other_path(said) }}">a</a>': ["<a href>"],
        '<a href="{{ delete_path(machine.name, machine.host) }}">a</a>': [],
        '<a href="{{ delete_path(machine.name, machine.host) }},{{ said }}">a</a>': ["<a href>"],
        '<a href="/delete?names={{ said }}">a</a>': ["<a href>"],
        '<form action="{{ operation_path(method) }}"></form>': [],
        '<a href="/operations/{{ method }}">a</a>': ["<a href>"],
        '<a href="{{ operation_path(method) }}?go={{ said }}">a</a>': ["<a href>"],
    }
    assert {text: scanned(text) for text in bad} == bad
