"""The first run's second leg and the unlock card: lib/claude_vm/control/service/setup.py, page/tasks.py and the lock
card of page/screens.py (docs/architecture/engine/11-control.md §16.11).

The hosting plan's task list (its sections 19.3 and 19.5) is the service's. The VM defaults are the fleet's own
settings, written through settings.set with its checks, audit and approval; every other task's answers are kept in the
service's store, changeable later, each held to its field and all of them that task's own, a secret's shape refused in
any. Each task's status is worked out at every read from those, the key holder's names and refusals (never a value),
the fleet's newest documents and whether notifications are sent. An API key a choice needs goes to the key holder's
secret.put alone, after the answer is kept, and into no row; a choice that leaves it takes it out (secret.remove).
Where the store did not open by itself, the fleet's page draws the card that takes the passphrase, the ceremony L35's
/unlock serves, and says that every document is from before the restart. The first leg stays questions at a terminal:
control has no --page. The browser job is L41's; these hold what it would, in the test's own process.
"""

from __future__ import annotations

import asyncio
import contextlib
import html.parser
import json
import logging
import re
import secrets
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

import httpx2
import markupsafe
import pytest

from claude_vm.control import names
from claude_vm.control.job import apikey, github
from claude_vm.control.keys.store import GITHUB_APP_ID, GITHUB_LOGIN
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    attention,
    audit,
    controls,
    credentials,
    holder,
    jobs,
    main,
    settings,
    setup,
    store,
)
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import screens, session, tasks

NOW = 1_000_000
NAME = "control.stand-in.ts.net"
ORIGIN = f"https://{NAME}"
PHONE = "100.64.0.7"
CANNED = "sk-ant-canned-0123456789"
REFUSED = "sk-ant-refused-0123456789"
ADD_PHONE = "/control?add=phone#add"
SILENT = "sk-ant-silent-0123456789"
UNHANDED = "sk-ant-unhanded-0123456789"
UNCHECKED = "sk-ant-unchecked-0123456789"
MODE = "claude_code_remote_control_permission_mode"
TOKEN = "ghp_" + "l40canned" * 4
JOB = "3f9a0c1e7b2d4a58"
S = setup.Status
ALL = frozenset({GITHUB_LOGIN, GITHUB_APP_ID, setup.API_KEY})
NONE: frozenset[str] = frozenset()


def _facts(
    answers: Mapping[str, Mapping[str, str]] | None = None,
    held: frozenset[str] | None = ALL,
    sealed: bool = False,
    machines: int | None = 1,
    notifies: bool = True,
    refused: frozenset[str] = NONE,
    rows: Mapping[str, object] | None = None,
) -> setup.Facts:
    names = None if held is None else holder.Names(held, refused)
    return setup.Facts(answers or {}, names, sealed, machines, notifies, rows or {})


GH = {"github": {"way": "signin"}}
APP = {"github": {"way": "app"}}
KEY = {"claude": {"way": "key"}}
EACH = {"claude": {"way": "each"}}
STATUSES = [
    ("github", _facts(held=NONE), (S.NOT_STARTED, "")),
    ("github", _facts(held=frozenset({GITHUB_APP_ID})), (S.NOT_STARTED, "")),
    # test: signed in from elsewhere, the task never answered, is done, not "Not started" (finding F3, card L8).
    ("github", _facts(), (S.COMPLETED, "")),
    ("github", _facts(refused=frozenset({GITHUB_LOGIN})), (S.PROBLEM, setup.REFUSED_LOGIN)),
    ("github", _facts(held=None), (S.NOT_STARTED, "")),
    ("github", _facts(GH), (S.COMPLETED, "")),
    ("github", _facts(GH, NONE), (S.IN_PROGRESS, setup.WAITING_LOGIN)),
    ("github", _facts(GH, refused=frozenset({GITHUB_LOGIN})), (S.PROBLEM, setup.REFUSED_LOGIN)),
    ("github", _facts(APP, frozenset({GITHUB_LOGIN})), (S.IN_PROGRESS, setup.WAITING_APP)),
    ("github", _facts(APP), (S.COMPLETED, "")),
    ("github", _facts({"github": {"way": "public"}}, None, sealed=True), (S.COMPLETED, "")),
    ("github", _facts(GH, None, sealed=True), (S.CANNOT, setup.SEALED)),
    ("github", _facts(GH, None), (S.PROBLEM, setup.UNREACHED)),
    ("claude", _facts(EACH, NONE), (S.COMPLETED, "")),
    ("claude", _facts(EACH), (S.PROBLEM, setup.OUTRANKS)),
    ("claude", _facts(KEY), (S.COMPLETED, "")),
    ("claude", _facts(KEY, frozenset({GITHUB_LOGIN})), (S.PROBLEM, setup.NO_KEY)),
    ("defaults", _facts(), (S.NOT_STARTED, "")),
    ("defaults", _facts({"defaults": {}}), (S.COMPLETED, "")),
    ("defaults", _facts(rows={"github_projects": []}), (S.COMPLETED, "")),
    ("notifications", _facts({"notifications": {"on": "on"}}), (S.COMPLETED, "")),
    ("notifications", _facts({"notifications": {"on": "on"}}, notifies=False), (S.CANNOT, setup.NO_NOTICES)),
    ("first_vm", _facts(), (S.CANNOT, "Choose how Claude signs in first.")),
    ("first_vm", _facts(KEY, NONE), (S.CANNOT, setup.NO_KEY)),
    ("first_vm", _facts(KEY, None, sealed=True), (S.CANNOT, setup.SEALED)),
    ("first_vm", _facts(EACH, NONE, machines=None), (S.NOT_STARTED, setup.NONE_READ)),
    ("first_vm", _facts(EACH, NONE, machines=0), (S.NOT_STARTED, "")),
    ("first_vm", _facts(EACH, NONE, machines=2), (S.COMPLETED, "")),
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
    defaults = setup.BY_NAME["defaults"].fields
    registry = [settings.row_of(one.name) for one in defaults]
    assert [one.default for one in defaults] == [setup.rendered(row.default) for row in registry if row is not None]
    assert [[choice.value for choice in one.choices] for one in defaults] == [
        list(row.choices) for row in registry if row is not None
    ]
    assert setup.ROWS == ("vm_cores", "vm_memory_mb", "vm_disk_size", "github_projects", MODE)
    assert sorted(setup.FORMS) == ["on", "way"]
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
    shapes = [TOKEN, "tskey-auth-l40canned0123", "AGE-SECRET-KEY-1" + "L40CANNED" + "Q" * 16, f"x{TOKEN}"]
    assert [setup.foreign(text) for text in [*shapes, CANNED, "sk-ant-api03-l40canned-0123456789"]] == [
        True,
        True,
        True,
        True,
        False,
        False,
    ]


@pytest.mark.anyio
async def test_a_key_holder_that_does_not_answer_and_a_count_that_fails_are_said_so_never_as_a_sealed_store(
    tmp_path: Path,
) -> None:
    """Review 568's P10: Setup.facts' two fallbacks."""

    async def unanswered() -> holder.Names | None:
        raise OSError("no key holder")

    async def uncounted() -> int | None:
        raise RuntimeError("no status")

    async def nothing(*given: object) -> None:
        return None

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        facts = await setup.Setup(opened, nothing, unanswered, uncounted, nothing).facts()
    assert facts == setup.Facts({}, None, False, None, False, {})
    answered = replace(facts, answers={**GH, **EACH})
    said = [setup.status(setup.BY_NAME[task], answered) for task in ("github", "first_vm")]
    assert said == [(S.PROBLEM, setup.UNREACHED), (S.NOT_STARTED, setup.NONE_READ)]


@dataclass
class Keys:
    folder: Path
    given: list[tuple[str, str]] = field(default_factory=list)
    kept: set[str] = field(default_factory=set)
    removed: list[str] = field(default_factory=list)
    inputs: list[tuple[str, str, str]] = field(default_factory=list)
    unreached: bool = False

    async def put(self, name: str, value: str) -> None:
        if " " in value:
            raise api.Refused("secret.value")
        self.given.append((name, value))
        self.kept.add(name)

    async def remove(self, name: str) -> None:
        if self.unreached:
            raise OSError("no key holder")
        if name not in self.kept:
            raise api.Refused(setup.UNSET)
        self.kept.discard(name)
        self.removed.append(name)

    async def input(self, job: str, name: str, value: str) -> None:
        """The job's input taken, and its one event written as the job of apikey.check writes it for value."""
        if value == UNHANDED:
            raise api.Refused("arguments")
        self.inputs.append((job, name, value))
        verdict = {REFUSED: apikey.REFUSED, SILENT: None, UNCHECKED: apikey.UNCHECKED}.get(value, apikey.ACCEPTED)
        if verdict is not None:
            text = {
                apikey.REFUSED: apikey.REFUSED_SAID.format(why="401 authentication_error"),
                apikey.UNCHECKED: apikey.UNCHECKED_SAID.format(why="529 overloaded_error"),
            }.get(verdict, "")
            said = {"seq": 1, "kind": apikey.EVENT, "machine": None, "text": text, "data": {"verdict": verdict}}
            (self.folder / job / jobs.EVENTS).write_text(json.dumps(said) + "\n")


@dataclass
class Starter:
    started: list[Mapping[str, object]] = field(default_factory=list)
    lives: bool = False

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        self.started.append(arguments)

    def busy(self) -> bool:
        return False

    async def alive(self, job: str) -> bool:
        return self.lives

    async def cancel(self, job: str, by: str) -> bool:
        return False


@dataclass
class Holding:
    held: holder.Names | None | Exception = holder.Names(NONE)
    machines: int | None = None
    locked: bool | Exception = False

    async def names(self) -> holder.Names | None:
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
    starter: Starter
    asked: list[httpx2.Response] = field(default_factory=list[httpx2.Response])

    async def rows(self, query: str) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query).fetchall())

    async def answer(self, body: str, **more: str) -> httpx2.Response:
        """body posted; claude's form with a request of its own, a key's post approved once it asks and posted again,
        as a person's passkey and second save would (card L21j); the first answer kept in asked."""
        headers = {**self.headers, "origin": ORIGIN, "sec-fetch-site": "same-origin", "content-type": page_app.FORM}
        request = secrets.token_hex(8)
        if body.startswith("task=claude") and "request=" not in body:
            body = f"{body}&request={request}"
        posted = await self.client.post("/setup", headers={**headers, **more}, content=body)
        if "way=key" not in body or "Replacing the API key waits" not in posted.text:
            return posted
        self.asked.append(posted)
        query = "UPDATE approvals SET state = 'approved' WHERE request_id = ?"
        await self.store.write(lambda connection: connection.execute(query, (f"{request}.{setup.API_KEY}",)))
        return await self.client.post("/setup", headers={**headers, **more}, content=body)

    async def call(self, method: str, params: Mapping[str, object]) -> dict[str, Any]:
        headers = {**self.headers, "origin": ORIGIN, "sec-fetch-site": "same-origin", "content-type": page_app.JSON}
        posted = await self.client.post(f"/call/{method}", headers=headers, content=json.dumps(params).encode())
        return cast(dict[str, Any], posted.json())

    async def request_id(self) -> str:
        listed = await self.client.get("/setup", headers=self.headers)
        found = re.search(r'name="request" value="([0-9a-f]{16})"', listed.text)
        assert found is not None
        return found.group(1)


def _fleet(read_at: int) -> dict[str, Any]:
    vms = [{"name": "alpha", "vmid": 101, "kind": "vm", "state": "stopped", "status": "stopped", "needs_ssh": False}]
    report = {"proxmox": {"nodes": ["pve"]}, "vms": vms, "attention": [], "now": NOW}
    return {"now": NOW, "read_job": JOB, "hosts": {"pve": {"read_job": JOB, "read_at": read_at, "report": report}}}


async def _untold(device: str, name: str) -> None:
    raise AssertionError("the page's spend tells the key holder of no device's put")


async def _unwritten() -> None:
    return None


async def _no_machines(verb: str, given: Mapping[str, object]) -> list[approvals.Machine]:
    return []


@contextlib.asynccontextmanager
async def _shown(tmp_path: Path, read_at: int = NOW - 120) -> AsyncIterator[Shown]:
    holding, keys, starter = Holding(), Keys(tmp_path / "jobs"), Starter()
    keys.folder.mkdir()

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
        made = setup.Setup(opened, trail.act, holding.names, holding.counted, keys.remove)
        listing = approvals.Approvals(opened, trail.job, _no_machines, NAME, lambda: NOW)
        started = jobs.Jobs(opened, starter, trail.job, keys.folder, step=0.01)
        checking = started.operation(names.CHECK_API_KEY, None, apikey.PLAN)
        replacing = credentials.operation(listing, _untold)
        signing = started.operation(names.RENEW_GITHUB, None, github.PLAN, {"signin": api.Own("flag")})
        operations = (*made.operations(), *settings.operations(opened, listing), checking, replacing, signing)
        operations += controls.Controls(opened, listing, trail.act, _unwritten, {}.get, lambda: NOW).operations()
        served = api.Api("3.1.0", (api.Operation(screens.STATUS, "status", status), *operations))
        admitted = admission.Admission(served, opened, {}, rewrite, clock=lambda: NOW)
        listed = Listed()
        passkeys = cast(Any, holding)
        page = page_app.Page(
            NAME,
            served,
            admitted,
            started,
            keys,
            trail.act,
            whois,
            passkeys=passkeys,
            attention=listed,
            ready=credentials.ready(listing),
        )
        token = await session.opened(opened, "phone1", "nPHONE1", clock=lambda: NOW)
        assert token is not None
        headers = {"x-forwarded-for": PHONE, "x-forwarded-host": NAME, "cookie": f"{session.COOKIE}={token}"}
        transport = httpx2.ASGITransport(app=page_app.application(page))
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
            yield Shown(client, opened, keys, holding, listed, headers, starter)
        await started.aclose()
        await trail.aclose()


def _escaped(text: str) -> str:
    return str(markupsafe.escape(text))


class _Drawn(html.parser.HTMLParser):
    """A drawn page's pills (each one's status, the class beside pill, and its words), its links, and the classes of
    its cards (article)."""

    def __init__(self) -> None:
        super().__init__()
        self.pills: list[tuple[str, str]] = []
        self.hrefs: list[str] = []
        self.cards: list[set[str]] = []
        self.pill: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        classes = str(given.get("class") or "").split()
        if tag == "span" and classes[:1] == ["pill"]:
            self.pill = " ".join(classes[1:])
            self.pills.append((self.pill, ""))
        elif tag == "a" and given.get("href") is not None:
            self.hrefs.append(str(given["href"]))
        elif tag in ("article", "table"):
            self.cards.append(set(classes))

    def handle_data(self, data: str) -> None:
        if self.pill is not None:
            self.pills[-1] = (self.pill, self.pills[-1][1] + data)

    def handle_endtag(self, tag: str) -> None:
        self.pill = None if tag == "span" else self.pill


def _drawn(body: str) -> _Drawn:
    drawn = _Drawn()
    drawn.feed(body)
    drawn.close()
    return drawn


def _main(body: str) -> str:
    """The page's own part, its main: the shell's navigation around it links every screen from each page."""
    return body.split("<main", 1)[1].split("</main>", 1)[0]


def _pills(body: str) -> list[tuple[str, str]]:
    return _drawn(body).pills


def _done(body: str) -> tuple[int, int] | None:
    found = re.search(r"\b(\d+) of (\d+) done\b", " ".join(body.split()))
    return None if found is None else (int(found[1]), int(found[2]))


def _defaults(cores: str, memory: str, disk: str, repos: str, request: str, mode: str = "default") -> str:
    return f"task=defaults&vm_cores={cores}&vm_memory_mb={memory}&vm_disk_size={disk}&github_projects={repos}" + (
        f"&{MODE}={mode}&request={request}"
    )


@pytest.mark.anyio
async def test_an_answer_is_the_service_s_kept_changeable_audited_and_refused_out_of_its_task_s_form(
    tmp_path: Path,
) -> None:
    async with _shown(tmp_path) as shown:
        listed = await shown.client.get("/setup", headers=shown.headers)
        assert listed.status_code == 200
        assert _pills(listed.text) == [
            ("", "Not started"),
            ("", "Not started"),
            ("", "Not started"),
            ("", "Cannot start yet"),
            ("", "Cannot start yet"),
        ]
        assert _done(listed.text) == (0, 5) and 'id="github" open' in listed.text and 'value="4096"' in listed.text
        assert 'href="/new"' not in _main(listed.text) and 'name="on"' not in listed.text

        kept = [
            await shown.answer("task=github&way=app"),
            await shown.answer("task=claude&way=each&secret="),
            await shown.answer(_defaults("4", "8192", "64G", "", await shown.request_id())),
            await shown.answer("task=github&way=public"),
        ]
        assert [(answer.status_code, answer.headers.get("location")) for answer in kept] == [(303, "/setup")] * 4
        shown.holding.machines = 0
        again = await shown.client.get("/setup", headers=shown.headers)
        assert _pills(again.text) == [
            ("ok", "Completed"),
            ("ok", "Completed"),
            ("ok", "Completed"),
            ("", "Cannot start yet"),
            ("", "Not started"),
        ]
        assert 'value="public" checked' in again.text and 'value="8192"' in again.text
        assert 'href="/new"' in _main(again.text)
        assert _done(again.text) == (3, 5) and 'id="first_vm" open' in again.text

        asking = await shown.request_id()
        repos = _defaults("4", "8192", "64G", "my-app,my-lib", asking)
        waits = await shown.answer(repos)
        approval = (await shown.rows("SELECT id FROM approvals"))[0][0]
        approve = "UPDATE approvals SET state = 'approved' WHERE id = ?"
        await shown.store.write(lambda connection: connection.execute(approve, (approval,)))
        approved = await shown.answer(repos)
        assert waits.status_code == 400 and f'name="request" value="{asking}"' in waits.text
        label = setup.BY_NAME["defaults"].fields[3].label
        assert (
            _escaped(tasks.WAITS.format(label=label, approval=approval)) in waits.text
            and 'value="my-app,my-lib"' in waits.text
        )
        assert (approved.status_code, approved.headers.get("location")) == (303, "/setup")

        refused = [
            await shown.answer("task=claude&way=signin&secret="),
            await shown.answer(_defaults("four", "8192", "64G", "my-app,my-lib", await shown.request_id())),
            await shown.answer(_defaults("4", "8192", TOKEN, "my-app,my-lib", await shown.request_id())),
            await shown.answer(f"task=github&way={TOKEN}"),
        ]
        assert [answer.status_code for answer in refused] == [400] * 4
        assert all("There is a problem" in answer.text and TOKEN not in answer.text for answer in refused)
        assert _escaped(setup.REFUSALS[setup.FIELDS].message) in refused[0].text
        assert _escaped(f"Cores: not kept: {settings.REFUSALS[settings.VALUE].message}.") in refused[1].text
        assert _escaped(settings.REFUSALS[settings.SECRET].message) in refused[2].text
        assert _escaped(setup.REFUSALS[setup.SECRET].message) in refused[3].text
        odd = [
            await shown.answer("task=first_vm"),
            await shown.answer("task=nothing&way=app"),
            await shown.answer("task=github&way=app&vm_cores=4"),
            await shown.answer("task=github&way=app&way=public"),
            await shown.answer(_defaults("4", "8192", "64G", "", "not-a-request")),
            await shown.answer("task=github&way=app", origin="https://elsewhere.example"),
            await shown.answer("task=github&way=app", **{"content-type": page_app.JSON}),
        ]
        assert [answer.status_code for answer in odd] == [400, 400, 400, 400, 400, 403, 415]
        partial = await shown.call(setup.ANSWER, {"task": "github"})
        rows_task = await shown.call(setup.ANSWER, {"task": "defaults", "way": "app"})
        assert [said["error"]["data"]["code"] for said in (partial, rows_task)] == [setup.FIELDS] * 2
        nobody = await shown.client.get("/setup", headers={**shown.headers, "cookie": ""})
        assert (nobody.status_code, nobody.headers.get("location")) == (303, "/signin")

        answers = await shown.rows("SELECT subject, outcome FROM audit WHERE operation = 'setup.answer' ORDER BY seq")
        changes = await shown.rows("SELECT subject, outcome FROM audit WHERE operation = 'settings.set' ORDER BY seq")
        stored = dict(await shown.rows("SELECT name, value FROM settings"))
        whole = await shown.rows("SELECT * FROM audit")
    assert answers == [
        ("github", "admitted"),
        ("claude", "admitted"),
        ("defaults", "admitted"),
        ("github", "admitted"),
        ("defaults", "admitted"),
        ("claude", "setup.fields"),
        ("github", "setup.secret"),
        ("first_vm", "setup.fields"),
        ("github", "setup.fields"),
        ("defaults", "setup.fields"),
    ]
    assert changes == [
        ("vm_cores", "set"),
        ("vm_memory_mb", "set"),
        ("vm_disk_size", "set"),
        (None, approvals.REQUIRED),
        (None, "admitted"),
        ("github_projects", "set"),
        ("vm_cores", settings.VALUE),
        ("vm_disk_size", settings.SECRET),
    ]
    assert sorted(stored) == [
        "github_projects",
        "setup.claude",
        "setup.defaults",
        "setup.github",
        "vm_cores",
        "vm_disk_size",
        "vm_memory_mb",
    ]
    assert [json.loads(str(stored[name])) for name in setup.ROWS[:4]] == [4, 8192, "64G", ["my-app", "my-lib"]]
    assert '"way":"public"' in str(stored["setup.github"]) and '"by":"phone1"' in str(stored["setup.github"])
    assert not any(isinstance(cell, str) and TOKEN in cell for row in whole for cell in row)


@pytest.mark.anyio
async def test_connect_github_starts_the_controller_s_sign_in_where_it_is_still_to_be_made(tmp_path: Path) -> None:
    """Card L8: saving Connect GitHub's sign-in, with no login kept or one GitHub refuses, keeps the answer and starts
    the renewal's sign-in, no VM named, and goes to its run, which shows the code; with a good login it starts nothing,
    and a start refused is said on the task, the answer kept. The list counts a login kept elsewhere as done."""
    async with _shown(tmp_path) as shown:
        shown.starter.lives = True
        went = await shown.answer("task=github&way=signin")
        assert went.status_code == 303 and re.fullmatch(r"/runs/[0-9a-f]{16}", went.headers["location"])
        assert shown.starter.started == [{"signin": True}]
        assert await shown.rows("SELECT name FROM settings WHERE name = 'setup.github'") == [("setup.github",)]
        busy = await shown.answer("task=github&way=signin")
        assert busy.status_code == 400 and "the sign-in to GitHub did not start" in busy.text
        assert f'<a href="{went.headers["location"]}">Open that run</a>' in busy.text
        assert len(shown.starter.started) == 1
        shown.holding.held = holder.Names(frozenset({GITHUB_LOGIN}))
        kept = await shown.answer("task=github&way=signin")
        assert (kept.status_code, kept.headers["location"], len(shown.starter.started)) == (303, "/setup", 1)
        await shown.store.write(lambda connection: connection.execute("DELETE FROM settings"))
        listed = await shown.client.get("/setup", headers=shown.headers)
        assert _pills(listed.text)[0] == ("ok", "Completed") and _done(listed.text) == (1, 5)


@pytest.mark.anyio
async def test_an_api_key_goes_to_the_key_holder_alone_after_its_answer_is_kept_and_into_no_row(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG)

    def unwritten(*given: object) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    async with _shown(tmp_path) as shown:
        drawn = await shown.client.get("/setup", headers=shown.headers)
        empty = await shown.answer("task=claude&way=key&secret=")
        foreign = await shown.answer(f"task=claude&way=key&secret={TOKEN}")
        with monkeypatch.context() as patched:
            patched.setattr(setup, "_keep", unwritten)
            unkept = await shown.answer(f"task=claude&way=key&secret={CANNED}")
        handed = await shown.answer(f"task=claude&way=key&secret={CANNED}")
        shown.holding.held = holder.Names(frozenset({setup.API_KEY}))
        listed = await shown.client.get("/setup", headers=shown.headers)
        spaced = await shown.answer("task=claude&way=key&secret=sk-ant-canned+0123456789")
        taken = await shown.answer(f"task=claude&way=each&secret={CANNED}")
        outranked = await shown.client.get("/setup", headers=shown.headers)
        shown.keys.kept.add(setup.API_KEY)
        shown.keys.unreached = True
        unreached = await shown.answer("task=claude&way=each&secret=")
        monkeypatch.setattr(tasks, "DEVICE_METHODS", {admission.Kind.COMPUTER: frozenset()})
        barred = await shown.answer(f"task=claude&way=key&secret={CANNED}")
        query = "SELECT operation, subject, outcome FROM audit WHERE operation != ? ORDER BY seq"
        rows = await shown.store.read(lambda connection: connection.execute(query, (names.CHECK_API_KEY,)).fetchall())
        asked = await shown.rows("SELECT operation FROM approvals ORDER BY rowid")
        dumped = await shown.store.read(lambda connection: "\n".join(connection.iterdump()))
    field_drawn = '<input type="text" class="masked" name="secret" autocomplete="off"'
    assert field_drawn in drawn.text and 'type="password"' not in drawn.text
    assert (empty.status_code, tasks.PASTE in empty.text) == (400, True)
    assert (foreign.status_code, _escaped(tasks.FOREIGN) in foreign.text, TOKEN in foreign.text) == (400, True, False)
    assert unkept.status_code == 400 and "Not kept: " in unkept.text
    assert (handed.status_code, handed.headers.get("location")) == (303, "/setup")
    assert _pills(listed.text)[1][0] == "ok"
    said = _escaped(f"The controller's store did not take the key: {page_app.refusal('secret.value')['message']}.")
    assert spaced.status_code == 400 and said in spaced.text
    assert (taken.status_code, unreached.status_code, barred.status_code) == (303, 303, 403)
    assert _pills(outranked.text)[1][0] == "bad" and _escaped(setup.OUTRANKS) in outranked.text
    assert shown.keys.given == [(setup.API_KEY, CANNED)] and shown.keys.removed == [setup.API_KEY]
    assert rows == [
        ("secret.replace", None, approvals.REQUIRED),
        ("input.put", apikey.INPUT, "admitted"),
        ("secret.replace", None, approvals.REQUIRED),
        ("input.put", apikey.INPUT, "admitted"),
        ("setup.answer", "claude", "admitted"),
        ("secret.replace", setup.API_KEY, "admitted"),
        ("secret.put", setup.API_KEY, "admitted"),
        ("setup.answer", "claude", "admitted"),
        ("secret.remove", setup.API_KEY, "admitted"),
        ("setup.answer", "claude", "admitted"),
        ("secret.remove", setup.API_KEY, "internal"),
    ]
    waits = _escaped(tasks.KEY_WAITS.split("(")[0])
    assert [waits in answer.text and answer.status_code == 400 for answer in shown.asked] == [True, True]
    assert [json.loads(row[0])["arguments"] for row in asked] == [{"name": setup.API_KEY}] * 2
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
    assert any({"fleet", "faded"} <= card for card in _drawn(locked.text).cards) and 'href="/unlock"' not in locked.text
    assert "0 of 5 setup tasks done." in locked.text and 'href="/setup"' in _main(locked.text)
    assert (
        'data-ceremony=""' in unknown.text
        and 'href="/unlock"' in unknown.text
        and "before the restart" not in unknown.text
    )
    assert "The store is locked" not in opened.text and all("faded" not in card for card in _drawn(opened.text).cards)
    assert "setup tasks done" not in done.text and 'href="/setup"' not in _main(done.text)


@pytest.mark.anyio
async def test_set_up_names_a_missing_second_approver_and_leads_to_adding_a_phone_then_says_the_phone_enrolled(
    tmp_path: Path,
) -> None:
    keyed = (
        "INSERT INTO passkeys (id, device, credential, counter, backup_eligible, backed_up, added_at) "
        "SELECT ?, id, x'02', 0, 0, 0, 1 FROM devices WHERE name = ?"
    )
    computer = (
        "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at) "
        "VALUES ('laptop1', 'computer', 'ssh-ed25519 AAAA', 'SHA256:laptop', 'nLAPTOP1', 0)"
    )
    async with _shown(tmp_path) as shown:
        await shown.store.write(lambda connection: connection.execute(computer))
        await shown.store.write(lambda connection: connection.execute(keyed, (b"1", "laptop1")))
        missing = await shown.client.get("/setup", headers=shown.headers)
        adding = await shown.client.get(ADD_PHONE.partition("#")[0], headers=shown.headers)
        await shown.store.write(lambda connection: connection.execute(keyed, (b"2", "phone1")))
        phoned = await shown.client.get("/setup", headers=shown.headers)
        revoked = "UPDATE devices SET revoked_at = 1 WHERE name = 'laptop1'"
        await shown.store.write(lambda connection: connection.execute(revoked))
        alone = await shown.client.get("/setup", headers=shown.headers)
    assert missing.status_code == phoned.status_code == adding.status_code == 200
    assert _escaped(tasks.UNAPPROVED) in missing.text and ADD_PHONE in _drawn(missing.text).hrefs
    assert '<option value="phone" selected>' in adding.text and 'id="add"' in adding.text
    assert adding.text.count(" selected>") == 1 and '<details class="sect" open>' in adding.text
    assert _escaped(tasks.PHONES.format(names="phone1")) in phoned.text
    assert tasks.UNAPPROVED[:30] not in phoned.text and ADD_PHONE not in _drawn(phoned.text).hrefs
    assert "?add=computer" not in phoned.text
    computer = '<a class="btn primary" href="/control?add=computer#add">Add a computer</a>'
    assert _escaped(tasks.UNCOMPUTED) in alone.text and computer in alone.text
    assert ADD_PHONE not in _drawn(alone.text).hrefs
    two = [{"name": name, "kind": "computer", "fingerprint": "SHA256:x"} for name in ("laptop1", "laptop2")]
    keys = [{"device": "laptop1"}, {"device": "laptop2"}]
    assert tasks.approvers({"result": {"devices": two, "passkeys": keys}}) == tasks.Approvers(
        tasks.SECOND.format(names="laptop1, laptop2"), ""
    )
    one = tasks.approvers({"result": {"devices": two, "passkeys": keys[:1]}})
    twice = tasks.approvers({"result": {"devices": two, "passkeys": keys[:1] * 2}})
    assert one == twice == tasks.Approvers(tasks.UNAPPROVED, "phone")
    alone = [{"name": "phone1", "kind": "computer"}, two[0]]
    phone = tasks.approvers({"result": {"devices": alone, "passkeys": [{"device": "phone1"}]}})
    assert phone == tasks.Approvers(tasks.UNCOMPUTED, "computer")
    assert tasks.approvers({"error": {"message": "no"}}) is None


@pytest.mark.anyio
async def test_the_service_s_list_reads_the_key_holder_s_names_the_settings_and_the_status_operation_it_is_joined_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[object] = []
    removed: list[str] = []

    async def names(self: holder.Holder) -> holder.Names | None:
        return holder.Names(frozenset({GITHUB_LOGIN}))

    async def remove(self: holder.Holder, name: str) -> None:
        removed.append(name)

    def counted(answer: object) -> int | None:
        read.append(answer)
        return 1

    monkeypatch.setattr(admission, "accounts", lambda: {})
    monkeypatch.setattr(holder.Holder, "held", names)
    monkeypatch.setattr(holder.Holder, "remove", remove)
    monkeypatch.setattr(setup, "machines", counted)
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(
            lambda connection: connection.execute(
                "INSERT INTO devices (name, kind, node, added_at) VALUES ('phone1', 'computer', 'nPHONE1', 0)"
            )
        )
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"), clock=lambda: NOW)
        made = main.parts(opened, trail, NAME, "3.1.0", folder=tmp_path)
        caller = api.Caller(frozenset({setup.TASKS, setup.ANSWER, settings.SET}), device="phone1")
        for method, given in (
            (setup.ANSWER, {"task": "github", "way": "signin"}),
            (setup.ANSWER, {"task": "claude", "way": "each"}),
            (settings.SET, {"name": "vm_cores", "value": "4", "request_id": "r1"}),
            (setup.ANSWER, {"task": "notifications", "on": "off"}),
        ):
            assert "result" in await made.api.dispatch(api.Request(method, given), caller)
        listed = await made.api.dispatch(api.Request(setup.TASKS, {}), caller)
        asked = "SELECT name FROM settings WHERE name LIKE 'setup.notifications%'"
        own = "SELECT 'setup.notifications.' || id FROM devices WHERE name = 'phone1'"
        kept = await opened.read(lambda connection: connection.execute(asked).fetchall())
        phone1 = await opened.read(lambda connection: connection.execute(own).fetchall())
        await trail.aclose()
    result = cast(dict[str, Any], listed["result"])
    assert [line["status"] for line in result["tasks"]] == [
        S.COMPLETED,
        S.COMPLETED,
        S.COMPLETED,
        S.CANNOT,
        S.COMPLETED,
    ]
    assert result["tasks"][2]["answers"] == {"vm_cores": "4"} and removed == [setup.API_KEY]
    assert result["done"] is True and len(read) == 1 and isinstance(read[0], dict) and "hosts" in read[0]
    assert kept == phone1


@pytest.mark.anyio
async def test_an_answer_that_would_take_a_secret_out_is_refused_while_a_retire_holds_the_controller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 681's L4: the retire has taken the store's digest, so while held an answer that leaves a task's secret
    way is refused controller.held, kept nowhere and removing nothing; one that removes no secret is kept."""
    removed: list[str] = []

    async def remove(self: holder.Holder, name: str) -> None:
        removed.append(name)

    monkeypatch.setattr(admission, "accounts", lambda: {})
    monkeypatch.setattr(holder.Holder, "remove", remove)
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        held = "INSERT INTO settings (name, value, changed_at) VALUES ('retire.held', 'phone1', 0)"
        await opened.write(lambda connection: connection.execute(held))
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"), clock=lambda: NOW)
        made = main.parts(opened, trail, NAME, "3.1.0", folder=tmp_path)
        caller = api.Caller(frozenset({setup.ANSWER}), device="phone1")
        each = await made.api.dispatch(api.Request(setup.ANSWER, {"task": "claude", "way": "each"}), caller)
        signin = await made.api.dispatch(api.Request(setup.ANSWER, {"task": "github", "way": "signin"}), caller)
        kept = await opened.read(lambda connection: connection.execute("SELECT name FROM settings").fetchall())
        await trail.aclose()
    assert each["error"]["data"]["code"] == "controller.held" and removed == []  # type: ignore[index]
    assert "result" in signin and ("setup.claude",) not in kept


@pytest.mark.anyio
async def test_the_key_holder_s_names_are_read_from_its_status_never_a_value_and_none_while_it_is_sealed() -> None:
    said = [
        {"sealed": False, "secrets": {GITHUB_LOGIN: 3, setup.API_KEY: 1}, "refused": [GITHUB_LOGIN]},
        {"sealed": True, "secrets": {GITHUB_LOGIN: 3}, "refused": []},
        {"sealed": False},
    ]
    asked: list[tuple[str, object]] = []

    async def answered(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while line := await reader.readline():
            request = json.loads(line)
            if request["method"] != "devices.set":
                asked.append((request["method"], request["params"]))
            result = said.pop(0) if request["method"] == "status" else {}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}).encode() + b"\n")
            await writer.drain()
        writer.close()

    with tempfile.TemporaryDirectory(prefix="l40-", dir="/tmp") as folder:
        async with await store.Store.open(Path(folder) / "store.sqlite") as opened:
            async with await asyncio.start_unix_server(answered, str(Path(folder) / "k")):
                keys = holder.Holder(opened, Path(folder) / "k", wait=2)
                found = [await keys.held() for _ in range(2)]
                with pytest.raises(ValueError, match="lists no names"):
                    await keys.held()
                await keys.remove(setup.API_KEY)
    assert found == [holder.Names(frozenset({GITHUB_LOGIN, setup.API_KEY}), frozenset({GITHUB_LOGIN})), None]
    assert asked[-1] == ("secret.remove", {"name": setup.API_KEY})


@pytest.mark.anyio
async def test_a_pasted_key_is_checked_by_its_job_and_one_the_api_refuses_is_said_refused_before_it_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The card's Done when: a key the API refuses is said refused, and neither the key nor the answer is kept; a check
    that says the key unchecked, or ends with no answer, or not in time, or whose key the key holder did not take,
    keeps nothing either. The job is started with no argument but its request: the key is in no row, file or
    argument."""
    monkeypatch.setattr(tasks, "CHECKS", 0.05)
    async with _shown(tmp_path) as shown:
        refused = await shown.answer(f"task=claude&way=key&secret={REFUSED}")
        unchecked = await shown.answer(f"task=claude&way=key&secret={UNCHECKED}")
        silent = await shown.answer(f"task=claude&way=key&secret={SILENT}")
        unhanded = await shown.answer(f"task=claude&way=key&secret={UNHANDED}")
        shown.starter.lives = True
        late = await shown.answer(f"task=claude&way=key&secret={SILENT}")
        shown.starter.lives = False
        unkept = await shown.rows("SELECT name FROM settings")
        accepted = await shown.answer(f"task=claude&way=key&secret={CANNED}")
        kept = await shown.rows("SELECT name FROM settings")
        left = "('apikey.check', 'secret.replace')"
        rows = await shown.rows(f"SELECT operation, subject, outcome FROM audit WHERE operation NOT IN {left}")
        started = await shown.rows("SELECT kind, arguments FROM jobs ORDER BY rowid")
        dumped = await shown.store.read(lambda connection: "\n".join(connection.iterdump()))
    assert [answer.status_code for answer in (refused, unchecked, silent, unhanded, late)] == [400] * 5
    assert _escaped(apikey.REFUSED_SAID.format(why="401 authentication_error")) in refused.text
    assert _escaped(apikey.UNCHECKED_SAID.format(why="529 overloaded_error")) in unchecked.text
    assert _escaped(tasks.UNANSWERED) in silent.text
    assert _escaped(tasks.UNHANDED.format(message=page_app.refusal("arguments")["message"])) in unhanded.text
    assert _escaped(tasks.LATE.format(seconds=0.05)) in late.text
    assert (accepted.status_code, unkept, kept) == (303, [], [("setup.claude",)])
    assert shown.keys.given == [(setup.API_KEY, CANNED)]
    assert [value for _, _, value in shown.keys.inputs] == [REFUSED, UNCHECKED, SILENT, SILENT, CANNED]
    assert rows == [
        ("input.put", apikey.INPUT, "admitted"),
        ("input.put", apikey.INPUT, "admitted"),
        ("input.put", apikey.INPUT, "admitted"),
        ("input.put", None, "arguments"),
        ("input.put", apikey.INPUT, "admitted"),
        ("input.put", apikey.INPUT, "admitted"),
        ("setup.answer", "claude", "admitted"),
        ("secret.put", setup.API_KEY, "admitted"),
    ]
    assert started == [(names.CHECK_API_KEY, "{}")] * 6 and shown.starter.started == [{}] * 6
    written = "".join(path.read_text() for path in sorted((tmp_path / "jobs").rglob("*")) if path.is_file())
    for key in (REFUSED, UNCHECKED, SILENT, UNHANDED, CANNED):
        assert key not in dumped and key not in written


@pytest.mark.anyio
async def test_remote_control_s_permission_mode_is_asked_with_its_registry_s_default_and_its_change_waits(
    tmp_path: Path,
) -> None:
    """Hosting plan 19.5's task 9: the mode with its default, the registry's; its row has no choices, so the page holds
    it to one word of letters; a change waits for an approval, as the row is listed. The form saved as drawn writes no
    setting, asks none and marks the task Completed; the mode is not asked once an API key turns Remote Control off."""
    async with _shown(tmp_path) as shown:
        drawn = await shown.client.get("/setup", headers=shown.headers)
        untouched = await shown.answer(_defaults("2", "4096", "32G", "", await shown.request_id()))
        after = await shown.client.get("/setup", headers=shown.headers)
        unshaped = await shown.answer(_defaults("2", "4096", "32G", "", await shown.request_id(), mode="--yolo"))
        asking = await shown.request_id()
        waits = await shown.answer(_defaults("2", "4096", "32G", "", asking, mode="acceptEdits"))
        approval = (await shown.rows("SELECT id FROM approvals"))[0][0]
        keyed = await shown.answer(f"task=claude&way=key&secret={CANNED}")
        unasked = await shown.client.get("/setup", headers=shown.headers)
        left = "task=defaults&vm_cores=3&vm_memory_mb=4096&vm_disk_size=32G&github_projects="
        left += f"&request={await shown.request_id()}"
        saved = await shown.answer(left)
        changes = await shown.rows("SELECT subject, outcome FROM audit WHERE operation = 'settings.set'")
        marks = await shown.rows("SELECT subject, outcome FROM audit WHERE operation = 'setup.answer'")
        stored = await shown.rows("SELECT name FROM settings ORDER BY name")
    field_drawn = f'<input type="text" name="{MODE}" value="default"'
    assert field_drawn in drawn.text and f'name="{MODE}" value="acceptEdits"' in waits.text
    assert (untouched.status_code, untouched.headers.get("location")) == (303, "/setup")
    assert _pills(after.text)[2] == ("ok", "Completed") and _done(after.text) == (1, 5)
    label = setup.BY_NAME["defaults"].fields[4].label
    assert unshaped.status_code == 400 and _escaped(tasks.UNSHAPED.format(label=label)) in unshaped.text
    assert waits.status_code == 400 and _escaped(tasks.WAITS.format(label=label, approval=approval)) in waits.text
    assert (keyed.status_code, saved.status_code) == (303, 303) and f'name="{MODE}"' not in unasked.text
    assert changes == [(None, approvals.REQUIRED), ("vm_cores", "set")]
    assert marks == [("defaults", "admitted"), ("claude", "admitted"), ("defaults", "admitted")]
    assert stored == [("setup.claude",), ("setup.defaults",), ("vm_cores",)]
