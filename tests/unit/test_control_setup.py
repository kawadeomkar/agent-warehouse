"""The first run's second leg and the unlock card: lib/claude_vm/control/service/setup.py, page/tasks.py and the lock
card of page/screens.py (docs/architecture/engine/11-control.md §16.11).

The hosting plan's task list (its sections 19.3 and 19.5) is the service's: each task's answers are kept in its store,
changeable later, each held to its field and all of them that task's own, and each task's status is worked out at
every read from those answers, the key holder's names (never a value), the fleet's newest documents and whether
notifications are sent. An API key a choice needs goes to the key holder's secret.put alone, after the answer is kept,
and into no row. Where the store did not open by itself, the fleet's page draws the card that takes the passphrase, the
ceremony L35's /unlock serves, and says that every document is from before the restart. The first leg stays questions
at a terminal: control has no --page. The browser job is L41's; these hold what it would, in the test's own process.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import tempfile
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import httpx2
import markupsafe
import pytest

from claude_vm.control.keys.store import GITHUB_APP_ID, GITHUB_LOGIN
from claude_vm.control.service import admission, api, attention, audit, holder, main, setup, store
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import screens, session, tasks
from claude_vm.schema.words import VERBS

NOW = 1_000_000
NAME = "control.stand-in.ts.net"
ORIGIN = f"https://{NAME}"
PHONE = "100.64.0.7"
CANNED = "sk-ant-canned-0123456789"
JOB = "3f9a0c1e7b2d4a58"
S = setup.Status
ALL = frozenset({GITHUB_LOGIN, GITHUB_APP_ID, setup.API_KEY})


def _facts(
    answers: Mapping[str, Mapping[str, str]] | None = None,
    held: frozenset[str] | None = ALL,
    sealed: bool = False,
    machines: int | None = 1,
    notifies: bool = True,
) -> setup.Facts:
    return setup.Facts(answers or {}, held, sealed, machines, notifies)


GH = {"github": {"way": "signin"}}
APP = {"github": {"way": "app"}}
KEY = {"claude": {"way": "key"}}
EACH = {"claude": {"way": "each"}}
STATUSES = [
    ("github", _facts(), (S.NOT_STARTED, "")),
    ("github", _facts(GH), (S.COMPLETED, "")),
    ("github", _facts(GH, frozenset()), (S.IN_PROGRESS, setup.WAITING_LOGIN)),
    ("github", _facts(APP, frozenset({GITHUB_LOGIN})), (S.IN_PROGRESS, setup.WAITING_APP)),
    ("github", _facts(APP), (S.COMPLETED, "")),
    ("github", _facts({"github": {"way": "public"}}, None, sealed=True), (S.COMPLETED, "")),
    ("github", _facts(GH, None, sealed=True), (S.CANNOT, setup.SEALED)),
    ("github", _facts(GH, None), (S.PROBLEM, setup.UNREACHED)),
    ("claude", _facts(EACH, frozenset()), (S.COMPLETED, "")),
    ("claude", _facts(KEY), (S.COMPLETED, "")),
    ("claude", _facts(KEY, frozenset({GITHUB_LOGIN})), (S.PROBLEM, setup.NO_KEY)),
    ("defaults", _facts({"defaults": dict.fromkeys(("cores", "memory", "disk", "repos"), "")}), (S.COMPLETED, "")),
    ("notifications", _facts({"notifications": {"on": "on"}}), (S.COMPLETED, "")),
    ("notifications", _facts({"notifications": {"on": "on"}}, notifies=False), (S.CANNOT, setup.NO_NOTICES)),
    ("first_vm", _facts(), (S.CANNOT, "Choose how Claude signs in first.")),
    ("first_vm", _facts(KEY, frozenset()), (S.CANNOT, "Choose how Claude signs in first.")),
    ("first_vm", _facts(EACH, machines=None), (S.NOT_STARTED, setup.NONE_READ)),
    ("first_vm", _facts(EACH, machines=0), (S.NOT_STARTED, "")),
    ("first_vm", _facts(EACH, machines=2), (S.COMPLETED, "")),
]


def test_each_task_s_status_comes_from_its_answers_the_key_holder_s_names_the_documents_and_notifications() -> None:
    assert [task.name for task in setup.TASK_LIST] == ["github", "claude", "defaults", "notifications", "first_vm"]
    assert [(task.optional, task.needs) for task in setup.TASK_LIST] == [
        (True, ()),
        (False, ()),
        (True, ()),
        (True, ()),
        (False, ("claude",)),
    ]
    assert [setup.status(setup.BY_NAME[task], facts) for task, facts, _ in STATUSES] == [
        wanted for _, _, wanted in STATUSES
    ]
    report = {"report": {"vms": [{"name": "alpha"}, {"name": "beta"}]}}
    assert [
        setup.machines(answer)
        for answer in (
            {"hosts": {"pve": report, "nuc": {"report": {"vms": []}}}},
            {"hosts": {"pve": {"report": {"vms": "odd"}}}},
            {"hosts": {}},
            {"failed": None},
            "odd",
        )
    ] == [2, 0, None, None, None]


def test_the_first_leg_stays_questions_at_a_terminal_and_control_has_no_page() -> None:
    """The card's Done when: control --page is an open option of the report, not built."""
    control = VERBS["control"]
    assert "page" not in {option.long for option in control.options} | {option.field for option in control.options}


@dataclass
class Keys:
    given: list[tuple[str, str]] = field(default_factory=list)
    refuse: bool = False

    async def put(self, name: str, value: str) -> None:
        if self.refuse:
            raise api.Refused("store.sealed")
        self.given.append((name, value))

    async def input(self, job: str, name: str, value: str) -> None:
        raise AssertionError("no input is posted here")


@dataclass
class Holding:
    held: frozenset[str] | None | Exception = frozenset()
    machines: int | None = None
    locked: bool | Exception = False

    async def names(self) -> frozenset[str] | None:
        if isinstance(self.held, Exception):
            raise self.held
        return self.held

    async def counted(self) -> int | None:
        return self.machines

    async def sealed(self) -> bool:
        if isinstance(self.locked, Exception):
            raise self.locked
        return self.locked

    async def pending(self, device: str) -> bool:
        return False


@dataclass
class Listed:
    said: list[attention.Item] = field(default_factory=list)

    async def items(self) -> list[attention.Item]:
        return self.said


@dataclass
class Shown:
    client: httpx2.AsyncClient
    store: store.Store
    keys: Keys
    holding: Holding
    listed: Listed
    headers: dict[str, str]

    async def rows(self, query: str) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query).fetchall())

    async def answer(self, body: str, **more: str) -> httpx2.Response:
        headers = {**self.headers, "origin": ORIGIN, "sec-fetch-site": "same-origin", "content-type": page_app.FORM}
        return await self.client.post("/setup", headers={**headers, **more}, content=body)


def _fleet(read_at: int) -> dict[str, Any]:
    vms = [{"name": "alpha", "vmid": 101, "kind": "vm", "state": "stopped", "status": "stopped", "needs_ssh": False}]
    report = {"proxmox": {"nodes": ["pve"]}, "vms": vms, "attention": [], "now": NOW}
    return {"now": NOW, "read_job": JOB, "hosts": {"pve": {"read_job": JOB, "read_at": read_at, "report": report}}}


@contextlib.asynccontextmanager
async def _shown(tmp_path: Path, read_at: int = NOW - 120) -> AsyncIterator[Shown]:
    holding = Holding()

    async def status(given: Mapping[str, object], caller: api.Caller) -> object:
        return _fleet(read_at)

    async def whois(address: str) -> str | None:
        return {PHONE: "nPHONE1"}.get(address)

    async def rewrite(devices: object) -> None:
        return None

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(
            lambda connection: connection.execute(
                "INSERT INTO devices (name, kind, node, added_at) VALUES ('phone1', 'computer', 'nPHONE1', 0)"
            )
        )
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"), clock=lambda: NOW)
        made = setup.Setup(opened, trail.act, holding.names, holding.counted)
        served = api.Api("3.1.0", (api.Operation(screens.STATUS, "status", status), *made.operations()))
        admitted = admission.Admission(served, opened, {}, rewrite, clock=lambda: NOW)
        keys, listed = Keys(), Listed()
        none, passkeys = cast(Any, None), cast(Any, holding)
        page = page_app.Page(NAME, served, admitted, none, keys, trail.act, whois, passkeys=passkeys, attention=listed)
        token = await session.opened(opened, "phone1", "nPHONE1", clock=lambda: NOW)
        assert token is not None
        headers = {"x-forwarded-for": PHONE, "x-forwarded-host": NAME, "cookie": f"{session.COOKIE}={token}"}
        transport = httpx2.ASGITransport(app=page_app.application(page))
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
            yield Shown(client, opened, keys, holding, listed, headers)
        await trail.aclose()


def _escaped(text: str) -> str:
    return str(markupsafe.escape(text))


def _pills(body: str) -> list[str]:
    return [part.split("</span>")[0] for part in body.split('<span class="pill')[1:]]


@pytest.mark.anyio
async def test_an_answer_is_the_service_s_kept_changeable_audited_and_refused_out_of_its_task_s_form(
    tmp_path: Path,
) -> None:
    async with _shown(tmp_path) as shown:
        listed = await shown.client.get("/setup", headers=shown.headers)
        assert listed.status_code == 200
        assert _pills(listed.text) == [
            ' ">Not started',
            ' ">Not started',
            ' ">Not started',
            ' ">Cannot start yet',
            ' ">Cannot start yet',
        ]
        assert "0 of 5 done" in listed.text and 'id="github" open' in listed.text
        assert 'href="/new"' not in listed.text and 'name="on"' not in listed.text

        kept = [
            await shown.answer("task=github&way=app"),
            await shown.answer("task=claude&way=each&secret="),
            await shown.answer("task=defaults&cores=4&memory=8G&disk=64G&repos=my-app,my-lib"),
            await shown.answer("task=github&way=public"),
        ]
        assert [(answer.status_code, answer.headers.get("location")) for answer in kept] == [(303, "/setup")] * 4
        shown.holding.machines = 0
        again = await shown.client.get("/setup", headers=shown.headers)
        assert _pills(again.text) == [
            ' ok">Completed',
            ' ok">Completed',
            ' ok">Completed',
            ' ">Cannot start yet',
            ' ">Not started',
        ]
        assert 'value="public" checked' in again.text and 'value="8G"' in again.text and 'href="/new"' in again.text
        assert "3 of 5 done" in again.text and 'id="first_vm" open' in again.text

        refused = [
            await shown.answer("task=claude&way=signin&secret="),
            await shown.answer("task=defaults&cores=0&memory=&disk=&repos="),
            await shown.answer("task=defaults&cores=4&memory=&disk=&repos=.hidden"),
        ]
        assert [answer.status_code for answer in refused] == [400] * 3
        assert all("There is a problem" in answer.text for answer in refused)
        assert all(_escaped(setup.REFUSALS[setup.FIELDS].message) in answer.text for answer in refused)
        odd = [
            await shown.answer("task=first_vm"),
            await shown.answer("task=nothing&way=app"),
            await shown.answer("task=github&way=app&cores=4"),
            await shown.answer("task=github&way=app&way=public"),
            await shown.answer("task=github&way=app", origin="https://elsewhere.example"),
            await shown.answer("task=github&way=app", **{"content-type": page_app.JSON}),
        ]
        assert [answer.status_code for answer in odd] == [400, 400, 400, 400, 403, 415]
        nobody = await shown.client.get("/setup", headers={**shown.headers, "cookie": ""})
        assert (nobody.status_code, nobody.headers.get("location")) == (303, "/signin")

        rows = await shown.rows("SELECT operation, subject, outcome FROM audit ORDER BY seq")
        stored = await shown.rows("SELECT name, value FROM settings ORDER BY name")
    assert rows == [
        ("setup.answer", "github", "admitted"),
        ("setup.answer", "claude", "admitted"),
        ("setup.answer", "defaults", "admitted"),
        ("setup.answer", "github", "admitted"),
        ("setup.answer", "claude", "setup.fields"),
        ("setup.answer", "defaults", "setup.fields"),
        ("setup.answer", "defaults", "setup.fields"),
        ("setup.answer", "first_vm", "setup.fields"),
    ]
    assert [name for name, _ in stored] == ["setup.claude", "setup.defaults", "setup.github"]
    assert '"way":"public"' in str(stored[2][1]) and '"by":"phone1"' in str(stored[2][1])


@pytest.mark.anyio
async def test_an_api_key_goes_to_the_key_holder_alone_after_its_answer_is_kept_and_into_no_row(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG)
    async with _shown(tmp_path) as shown:
        empty = await shown.answer("task=claude&way=key&secret=")
        handed = await shown.answer(f"task=claude&way=key&secret={CANNED}")
        shown.holding.held = frozenset({setup.API_KEY})
        listed = await shown.client.get("/setup", headers=shown.headers)
        shown.keys.refuse = True
        sealed = await shown.answer(f"task=claude&way=key&secret={CANNED}")
        ignored = await shown.answer(f"task=claude&way=each&secret={CANNED}")
        monkeypatch.setattr(tasks, "DEVICE_METHODS", {admission.Kind.COMPUTER: frozenset()})
        barred = await shown.answer(f"task=claude&way=key&secret={CANNED}")
        rows = await shown.rows("SELECT operation, subject, outcome FROM audit ORDER BY seq")
        dumped = await shown.store.read(lambda connection: "\n".join(connection.iterdump()))
    assert (empty.status_code, tasks.PASTE in empty.text) == (400, True)
    assert (handed.status_code, handed.headers.get("location")) == (303, "/setup")
    assert _pills(listed.text)[1] == ' ok">Completed'
    said = _escaped(f"The controller's store did not take the key: {page_app.refusal('store.sealed')['message']}.")
    assert sealed.status_code == 400 and said in sealed.text
    assert (ignored.status_code, barred.status_code) == (303, 403)
    assert shown.keys.given == [(setup.API_KEY, CANNED)]
    assert rows == [
        ("setup.answer", "claude", "admitted"),
        ("secret.put", setup.API_KEY, "admitted"),
        ("setup.answer", "claude", "admitted"),
        ("secret.put", None, "store.sealed"),
        ("setup.answer", "claude", "admitted"),
    ]
    printed = capfd.readouterr()
    assert CANNED not in dumped and CANNED not in printed.out + printed.err + caplog.text
    assert CANNED.encode() not in (tmp_path / "store.sqlite").read_bytes()


@pytest.mark.anyio
async def test_a_store_that_did_not_open_by_itself_draws_the_unlock_card_over_the_documents_from_before_the_restart(
    tmp_path: Path,
) -> None:
    sealed_item = attention.Item(screens.SEALED, "", {"level": "problem", "text": "The store is sealed."})
    async with _shown(tmp_path) as shown:
        shown.listed.said = [sealed_item]
        shown.holding.locked = True
        locked = await shown.client.get("/", headers=shown.headers)
        shown.holding.locked = OSError("no key holder")
        unknown = await shown.client.get("/", headers=shown.headers)
        shown.holding.locked = False
        shown.listed.said = []
        opened = await shown.client.get("/", headers=shown.headers)
        await shown.answer("task=claude&way=each&secret=")
        shown.holding.machines = 1
        done = await shown.client.get("/", headers=shown.headers)
    assert locked.status_code == 200
    assert 'data-ceremony="unlock"' in locked.text and 'id="passphrase"' in locked.text and 'id="go"' in locked.text
    assert "The store is locked" in locked.text and "Read 2 m ago, before the restart" in locked.text
    assert 'class="mc faded"' in locked.text and 'href="/unlock"' not in locked.text
    assert "0 of 5 setup tasks done." in locked.text and 'href="/setup"' in locked.text
    assert (
        'data-ceremony=""' in unknown.text
        and 'href="/unlock"' in unknown.text
        and "before the restart" not in unknown.text
    )
    assert "The store is locked" not in opened.text and 'class="mc faded"' not in opened.text
    assert "setup tasks done" not in done.text and 'href="/setup"' not in done.text


@pytest.mark.anyio
async def test_the_service_s_list_reads_the_key_holder_s_names_and_the_status_operation_it_is_joined_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[object] = []

    async def names(self: holder.Holder) -> frozenset[str] | None:
        return frozenset({GITHUB_LOGIN})

    def counted(answer: object) -> int | None:
        read.append(answer)
        return 1

    monkeypatch.setattr(admission, "accounts", lambda: {})
    monkeypatch.setattr(holder.Holder, "held", names)
    monkeypatch.setattr(setup, "machines", counted)
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"), clock=lambda: NOW)
        made = main.parts(opened, trail, NAME, "3.1.0", folder=tmp_path)
        caller = api.Caller(frozenset({setup.TASKS, setup.ANSWER}), device="phone1")
        for given in ({"task": "github", "way": "signin"}, {"task": "claude", "way": "each"}):
            assert "result" in await made.api.dispatch(api.Request(setup.ANSWER, given), caller)
        listed = await made.api.dispatch(api.Request(setup.TASKS, {}), caller)
        await trail.aclose()
    result = cast(dict[str, Any], listed["result"])
    assert [line["status"] for line in result["tasks"]] == [
        S.COMPLETED,
        S.COMPLETED,
        S.NOT_STARTED,
        S.CANNOT,
        S.COMPLETED,
    ]
    assert result["done"] is True and len(read) == 1 and isinstance(read[0], dict) and "hosts" in read[0]


@pytest.mark.anyio
async def test_the_key_holder_s_names_are_read_from_its_status_never_a_value_and_none_while_it_is_sealed() -> None:
    said = [
        {"sealed": False, "secrets": {GITHUB_LOGIN: 3, setup.API_KEY: 1}},
        {"sealed": True, "secrets": {GITHUB_LOGIN: 3}},
        {"sealed": False},
    ]

    async def answered(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while line := await reader.readline():
            asked = json.loads(line)
            result = said.pop(0) if asked["method"] == "status" else {}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": asked["id"], "result": result}).encode() + b"\n")
            await writer.drain()
        writer.close()

    with tempfile.TemporaryDirectory(prefix="l40-", dir="/tmp") as folder:
        async with await store.Store.open(Path(folder) / "store.sqlite") as opened:
            async with await asyncio.start_unix_server(answered, str(Path(folder) / "k")):
                keys = holder.Holder(opened, Path(folder) / "k", wait=2)
                found = [await keys.held() for _ in range(3)]
    assert found == [frozenset({GITHUB_LOGIN, setup.API_KEY}), None, None]
