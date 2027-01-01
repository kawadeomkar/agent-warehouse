"""The fleet-wide screens and All operations, lib/claude_vm/control/service/page/fleetwide.py and operations.py
(docs/architecture/engine/11-control.md §16.11).

/settings reads and changes the settings the controller keeps through the real settings operations, as the session's
caller, a listed one waiting for its approval; /hosts draws each host's machines, CPU and memory from the status
operation's documents, with their age; /credentials says each secret of the vault's list set, not set or not known,
never its value, and hands a new one to the key holder's put alone, once a passkey approved its entry; /operations
generates a form from each verb's schema, its line drawn as it is filled in, and lists every verb the page may not ask
as its command line. Every field of every verb is written by hand, generated, or left
out with a reason, and every line the page offers to copy parses back to the call it stands for. The status, logs and
deploy operations are stand-ins in their shapes, driven in the test's own process.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import re
import shlex
import urllib.parse
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx2
import pytest
import test_control_github
from test_control_approvals import BY_COMPUTER
from test_control_screens import WARM

from claude_vm.cli import mcp_backend, parse
from claude_vm.control import names
from claude_vm.control.job import github, github_check, main, status_read
from claude_vm.control.keys import store as key_store
from claude_vm.control.keys.service import PUT
from claude_vm.control.service import admission, api, approvals, audit, capacity, credentials, listing, store
from claude_vm.control.service import settings as kept
from claude_vm.control.service.audit import ADMITTED
from claude_vm.control.service.holder import Names
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import fleetwide, operations, screens, session
from claude_vm.fleet import registry
from claude_vm.schema.words import VERBS
from claude_vm.status import model
from claude_vm.vendors.github import Denied

NOW = 1_000_000
NAME = "control.stand-in.ts.net"
PHONE = "100.64.0.7"
JOB = "3f9a0c1e7b2d4a58"
GIB = 1 << 30
TOKEN_VALUE = "ghp_" + "Q" * 36
ORIGIN = {"origin": f"https://{NAME}", "sec-fetch-site": "same-origin"}
FORM = {**ORIGIN, "content-type": "application/x-www-form-urlencoded"}
SCRIPTED = {**FORM, "accept": "application/json"}
FORWARDED = {"x-forwarded-for": PHONE, "x-forwarded-host": NAME}
NOT_GENERATED = {
    ("deploy", "detach"),
    ("deploy", "verbosity"),
    ("destroy", "confirm"),
    ("destroy", "detach"),
    ("destroy", "host"),
    ("destroy", "names"),
    ("destroy", "set"),
    ("destroy", "take_over"),
    ("destroy", "verbosity"),
    ("login", "detach"),
    ("login", "verbosity"),
    ("logs", "follow"),
    ("logs", "save"),
    ("settings", "all"),
    ("settings", "changed"),
    ("settings", "host"),
    ("settings", "json"),
    ("settings", "name"),
    ("settings", "reset"),
    ("settings", "value"),
    ("status", "json"),
}


def _vm(name: str, state: str) -> dict[str, Any]:
    return {"name": name, "vmid": 100, "kind": "vm", "state": state, "status": state, "needs_ssh": False}


def _nodes(*listed: tuple[str, int, int]) -> list[Any]:
    """The capacity rows of nodes of Proxmox's /nodes listing (name, threads, GiB; no threads: not read), as the
    status read makes and cleans them, each a quarter busy with 4 GiB in use."""
    found = [
        {"node": node, "status": "online", **({"maxcpu": threads, "cpu": 0.25} if threads else {})}
        | ({"maxmem": gibibytes * GIB, "mem": 4 * GIB} if threads else {})
        for node, threads, gibibytes in listed
    ]
    return model.status_clean(model.status_capacity(found, [], "", ""))


BUILT = NOW - 40 * 86400
PRINTED = "<img src=x>"


def _storage(name: str, node: str, used: object, total: object, ours: object = None) -> dict[str, Any]:
    """A storage row of the report's (status/model.py's status_fleet), used and total in GiB, ours in bytes."""
    gib = {key: value * GIB if isinstance(value, int) else value for key, value in (("used", used), ("total", total))}
    return {"storage": name, "node": node, "type": "lvmthin", **gib, "ours": ours, "provisioned": None, "shared": False}


def _status() -> dict[str, Any]:
    pve = {
        "vms": [_vm("alpha", "running"), _vm("beta", "stopped")],
        "capacity": _nodes(("pve", 8, 16), ("pve2", 4, 32)),
        "storages": [
            _storage("local-lvm", "pve", 34, 141, 12 * GIB),
            _storage(f"{PRINTED}\nshared", "pve2", 61, 238) | {"shared": True},
            _storage("broken", "pve", 1, "141"),
            _storage("vast", "pve", 10**400, 141),
        ],
        "template": {"name": "ubuntu-noble", "node": "pve", "built": BUILT, "built_ago": model.ago(NOW - 120 - BUILT)},
        "others": {"count": 4, "vcpus": 8, "mem": 8 * GIB, "running": 2, "nodes": ["pve"]},
        "attention": [],
    }
    nuc = {"vms": [_vm("web", "running")], "capacity": _nodes(("nuc", 0, 0)), "attention": []}
    return {
        "now": NOW,
        "read_job": JOB,
        "hosts": {
            "pve": {"read_job": JOB, "read_at": NOW - 120, "report": pve},
            "nuc": {"read_job": JOB, "read_at": NOW - 120, "report": nuc},
        },
        "failed": None,
    }


@dataclass
class Keys:
    put_: list[tuple[str, str]] = field(default_factory=list)
    refuse: str | None = None
    removed: list[str] = field(default_factory=list)

    async def put(self, name: str, value: str) -> None:
        if self.refuse is not None:
            raise api.Refused(self.refuse)
        self.put_.append((name, value))

    async def remove(self, name: str) -> None:
        self.removed.append(name)

    async def input(self, job: str, name: str, value: str) -> None:
        raise AssertionError("no input is posted here")


@dataclass
class Shown:
    client: httpx2.AsyncClient
    cookie: dict[str, str]
    keys: Keys
    acts: list[tuple[object, ...]]
    asked: list[tuple[str, dict[str, object]]]
    answers: dict[str, object]
    opened: store.Store
    renewals: list[listing.Renewal]

    page: page_app.Page

    async def approve(self, approval: str) -> None:
        query = "UPDATE approvals SET state = 'approved' WHERE id = ?"
        await self.opened.write(lambda connection: connection.execute(query, (approval,)))

    async def dumped(self) -> str:
        def every(connection: Any) -> list[object]:
            tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            return [connection.execute(f"SELECT * FROM {table}").fetchall() for table in tables]

        return repr(await self.opened.read(every))

    async def get(self, path: str) -> httpx2.Response:
        return await self.client.get(path, headers={**FORWARDED, **self.cookie})

    async def post(self, path: str, body: Mapping[str, str], headers: Mapping[str, str] = FORM) -> httpx2.Response:
        sent = {**FORWARDED, **headers, **self.cookie}
        return await self.client.post(path, content=urllib.parse.urlencode(body), headers=sent)


async def _told(device: str, name: str) -> None:
    raise AssertionError("the page's spend tells the key holder of no device's put")


async def _machines(verb: str, given: Mapping[str, object]) -> list[approvals.Machine]:
    return []


@contextlib.asynccontextmanager
async def _shown(
    tmp_path: Path, kept_names: Sequence[str] | None = None, refused: Sequence[str] = ()
) -> AsyncIterator[Shown]:
    asked: list[tuple[str, dict[str, object]]] = []
    answers: dict[str, object] = {"status": _status(), "logs": {"jobs": [{"id": JOB, "kind": "deploy"}]}}
    answers |= {status_read.REFRESH: {"state": "running", status_read.JOB_ID: JOB}, names.RENEW_GITHUB: {"id": JOB}}
    renewals: list[listing.Renewal] = []
    acts: list[tuple[object, ...]] = []

    def stand_in(method: str) -> api.Handler:
        async def answer(given: Mapping[str, object], caller: api.Caller) -> object:
            asked.append((method, dict(given)))
            said = answers[method]
            if isinstance(said, api.Refused):
                raise said
            return said

        return answer

    async def whois(address: str) -> str | None:
        return {PHONE: "nPHONE1"}.get(address)

    async def rewrite(devices: object) -> None:
        return None

    async def act(*said: object) -> None:
        acts.append(said)

    async def held() -> Names | None:
        if kept_names is None:
            raise OSError("the key holder did not answer")
        return Names(frozenset(kept_names), frozenset(refused))

    async def renewed() -> listing.Renewal | None:
        return renewals[-1] if renewals else None

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(
            lambda connection: connection.executemany(
                "INSERT INTO devices (name, kind, node, public_key, fingerprint, added_at, enrolled_by)"
                f" VALUES (?, ?, ?, ?, ?, 0, {BY_COMPUTER})",
                [
                    ("phone1", "computer", "nPHONE1", None, None),
                    ("editor1", "editor", None, "ssh-ed25519 e", "SHA256:e"),
                ],
            )
        )
        trail = await audit.Trail.open(opened, str(tmp_path / "journal"), lambda: NOW, lambda fault: None)
        keys = Keys()
        approving = approvals.Approvals(opened, trail.job, _machines, f"https://{NAME}", lambda: NOW)
        request = {"request_id": api.Own("value", approvals._ID.fullmatch), "validate_only": api.Own("flag")}
        renewing = {**request, github.CHECK: api.Own("flag"), "signin": api.Own("flag")}
        served = api.Api(
            "3.1.0",
            (
                api.Operation(screens.STATUS, "status", stand_in("status")),
                api.Operation("logs", "logs", stand_in("logs")),
                api.Operation("deploy", "deploy", stand_in("deploy"), own=request),
                *kept.operations(opened, approving),
                credentials.operation(approving, _told),
                credentials.removal(approving, keys.remove),
                api.Operation(status_read.REFRESH, None, stand_in(status_read.REFRESH)),
                api.Operation(names.RENEW_GITHUB, None, stand_in(names.RENEW_GITHUB), own=renewing),
            ),
        )
        admitted = admission.Admission(served, opened, {}, rewrite, clock=lambda: NOW)
        ready = credentials.ready(approving)
        page = page_app.Page(
            NAME,
            served,
            admitted,
            Any,  # type: ignore[arg-type]
            keys,
            act,
            whois,
            held=held,
            ready=ready,
            renewed=renewed,
            clock=lambda: NOW,
        )
        token = await session.opened(opened, "phone1", "nPHONE1", clock=lambda: NOW)
        assert token is not None
        transport = httpx2.ASGITransport(app=page_app.application(page))
        try:
            async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
                cookie = {"cookie": f"{session.COOKIE}={token}"}
                yield Shown(client, cookie, keys, acts, asked, answers, opened, renewals, page)
        finally:
            await trail.aclose()


class _Read(HTMLParser):
    """A screen's words, lines, ages and headings, and the fields, their values, buttons and forms of its main region,
    and how many of those forms ask with a request ID: the shell's own forms (the view's switches, Sign out) are no
    screen's."""

    def __init__(self) -> None:
        super().__init__()
        self.main = False
        self.copies: list[str] = []
        self.codes: list[str] = []
        self.names: set[str] = set()
        self.buttons: set[str] = set()
        self.requests: list[str] = []
        self.values: dict[str, str] = {}
        self.forms = 0
        self.asking = 0
        self._asks = False
        self.text: list[str] = []
        self._code = False
        self.said: dict[tuple[str, str], str] = {}
        self.ages: dict[str, str] = {}
        self.meters: dict[tuple[str, str], str] = {}
        self._heading, self._bold, self._label, self._open = "", "", "", list[tuple[str, str, list[str]]]()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        said = dict(attrs)
        if tag == "meter":
            self.meters[self._heading, self._label] = str(said.get("value"))
        if tag in ("h2", "b", "span"):
            self._open.append((tag, str(said.get("class") or ""), []))
        if said.get("data-copy") is not None:
            self.copies.append(str(said["data-copy"]))
        self.main = self.main or tag == "main"
        if self.main and tag in ("input", "textarea") and said.get("name"):
            self.names.add(str(said["name"]))
            self.values[str(said["name"])] = str(said.get("value") or "")
        if self.main and said.get("name") == "request_id":
            self.requests.append(str(said.get("value")))
            self.asking += not self._asks
            self._asks = True
        self.forms += self.main and tag == "form"
        self._asks = self._asks and tag != "form"
        if self.main and tag == "button" and said.get("name") == "do":
            self.buttons.add(str(said.get("value")))
        self._code = tag == "code"

    def handle_endtag(self, tag: str) -> None:
        self._code = False
        self.main = self.main and tag != "main"
        if not self._open or self._open[-1][0] != tag:
            return
        _, kind, parts = self._open.pop()
        text = " ".join("".join(parts).split())
        if tag == "h2":
            self._heading = text
        elif tag == "b":
            self._bold = self._label = text
        elif "age" in kind.split():
            self.ages[self._heading] = text
        elif self._bold:
            self.said[self._heading, self._bold], self._bold = text, ""

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self._code:
            self.codes.append(data)
        for _, _, parts in self._open:
            parts.append(data)


def _read(body: str) -> _Read:
    found = _Read()
    found.feed(body)
    found.close()
    return found


def _words(body: str) -> str:
    return " ".join(" ".join(_read(body).text).split())


@dataclass
class _Credential:
    """A credential's row as /credentials draws it: its pill's words and mark, its Last checked words and time, each of
    its forms as its action and do, the dialogs its buttons open and those it holds, and whether it takes a value."""

    pill: tuple[str, str] = ("", "")
    checked: str = ""
    at: str = ""
    forms: list[tuple[str, str]] = field(default_factory=list)
    opens: set[str] = field(default_factory=set)
    dialogs: set[str] = field(default_factory=set)
    value: bool = False


class _Credentials(HTMLParser):
    """Each row of /credentials' table, by its entry (the row's id)."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: dict[str, _Credential] = {}
        self._row: _Credential | None = None
        self._pill: list[str] | None = None
        self._mark = ""
        self._checked: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        said = {key: value or "" for key, value in attrs}
        if tag == "tr" and said.get("id"):
            self._row = self.rows.setdefault(said["id"], _Credential())
        row = self._row
        if row is None:
            return
        if tag == "span" and "pill" in said.get("class", "").split():
            self._pill, self._mark = [], " ".join(each for each in said["class"].split() if each != "pill")
        if tag == "td" and said.get("data-label") == "Last checked":
            self._checked = []
        if tag == "time":
            row.at = said.get("datetime", "")
        if tag == "form" and said.get("method") == "post":
            row.forms.append((said.get("action", ""), ""))
        if tag == "input" and said.get("name") == "do" and row.forms:
            row.forms[-1] = (row.forms[-1][0], said.get("value", ""))
        if tag == "input" and said.get("name") == "value" and said.get("type") == "password":
            row.value = True
        if said.get("data-dialog"):
            row.opens.add(said["data-dialog"])
        if tag == "dialog":
            row.dialogs.add(said.get("id", ""))

    def handle_endtag(self, tag: str) -> None:
        if tag == "span" and self._pill is not None and self._row is not None:
            self._row.pill, self._pill = (" ".join("".join(self._pill).split()), self._mark), None
        if tag == "td" and self._checked is not None and self._row is not None:
            self._row.checked, self._checked = " ".join("".join(self._checked).split()), None
        if tag == "tr":
            self._row = None

    def handle_data(self, data: str) -> None:
        for parts in (self._pill, self._checked):
            if parts is not None:
                parts.append(data)


def _credentials(body: str) -> dict[str, _Credential]:
    found = _Credentials()
    found.feed(body)
    found.close()
    return found.rows


def _given(line: str) -> tuple[str, dict[str, object]]:
    read = parse.read(shlex.split(line)[1:])
    return read.verb, {key: value for key, value in read.values.items() if value not in (None, False, [], 0)}


def test_every_field_of_every_verb_is_written_by_hand_generated_or_left_out_with_a_reason() -> None:
    every = {(verb, name) for verb, row in VERBS.items() for name in mcp_backend.items(row)}
    found = operations.outcomes()
    assert set(found) == every
    assert {kind for kind, _ in found.values()} == {operations.HAND, operations.GENERATED, operations.LEFT_OUT}
    for (verb, name), (kind, said) in found.items():
        assert (kind == operations.GENERATED) == (not said), (verb, name)
        assert kind != operations.LEFT_OUT or operations.barred(verb) is not None or (verb, name) in NOT_GENERATED
    persons = {key for key, (kind, _) in found.items() if operations.barred(key[0]) is None}
    assert {key for key in persons if found[key][0] != operations.GENERATED} == NOT_GENERATED
    assert {said for kind, said in found.values() if kind == operations.HAND} == {fleetwide.SETTINGS, "/delete"}
    assert operations.path("destroy") == "/" and operations.schema("destroy")["properties"] == {}
    for verb in VERBS:
        made = operations.schema(verb)["properties"]
        assert isinstance(made, Mapping)
        assert set(made) == {name for (of, name), (kind, _) in found.items() if of == verb and kind == "generated"}


@pytest.mark.anyio
async def test_the_forms_hold_each_field_written_by_hand_or_generated_and_no_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _shown(tmp_path) as shown:
        settings_page = _read((await shown.get("/settings")).text)
        assert settings_page.names == {"name", "value", "request_id", "q", "changed"}
        assert settings_page.buttons == {"set", "reset"}
        for method, verb in (("logs", "logs"), ("deploy", "deploy")):
            answer = await shown.get(f"/operations/{method}")
            assert answer.status_code == 200
            generated = set(operations.schema(verb)["properties"])  # type: ignore[arg-type]
            asks = {"request_id"} if method == "deploy" else set()
            assert _read(answer.text).names == generated | asks
        every = (await shown.get("/operations")).text
        # test: finding 33 of card L43: a Home Screen app has no back button, so each fleet-wide page links the fleet
        for path in ("/operations", "/settings", "/hosts", "/credentials"):
            assert '<p class="small"><a href="/">Fleet</a></p>' in (await shown.get(path)).text, path
        for link in sorted(set(re.findall(r'<a href="(/[^"]*)"', every))):
            assert (await shown.get(link)).status_code == 200, link
        assert (await shown.get(operations.path("destroy"))).status_code == 200
        listed = _words(every)
        for verb in sorted(verb for verb in VERBS if operations.barred(verb) is not None):
            assert operations.form_line(verb) and operations.form_line(verb) in listed
        for method in ("settings.set", "status", "settings", "nothing", "hello"):
            assert (await shown.get(f"/operations/{method}")).status_code == 404
        _narrowed(shown, monkeypatch, lambda caller: dataclasses.replace(caller, methods=caller.methods - {"logs"}))
        assert 'href="/operations/logs"' not in (await shown.get("/operations")).text
        assert (await shown.get("/operations/logs")).status_code == 404
        assert (await shown.post("/operations/logs", {"job": JOB})).status_code == 404
        _narrowed(shown, monkeypatch, lambda caller: dataclasses.replace(caller, review=frozenset({"deploy"})))
        assert _read((await shown.get("/operations")).text).said["", "On the controller"] == "1"


def _narrowed(shown: Shown, monkeypatch: pytest.MonkeyPatch, narrow: Any) -> None:
    admitted = shown.page.admission
    page = admitted.page

    async def narrowed(digest: bytes, node: str) -> api.Caller | None:
        caller = await page(digest, node)
        return None if caller is None else narrow(caller)

    monkeypatch.setattr(admitted, "page", narrowed)


@pytest.mark.anyio
async def test_a_line_the_page_shows_parses_back_to_the_call_it_stands_for(tmp_path: Path) -> None:
    async with _shown(tmp_path) as shown:
        changed = await shown.post("/settings", {"name": "vm_cores", "value": "6", "do": "set", "request_id": "a" * 32})
        assert changed.status_code == 303
        page = _read((await shown.get("/settings")).text)
        lines = {line for line in page.copies}
        held = "aw settings vm_cores --value 6"
        assert held in lines and "aw settings vm_cores --reset" in lines
        assert _given(held) == ("settings", {"name": "vm_cores", "value": "6"})
        reset = await shown.post("/settings", {"name": "vm_cores", "value": "", "do": "reset", "request_id": "b" * 32})
        assert reset.status_code == 303
        page = _read((await shown.get("/settings")).text)
        for line in set(page.copies) | {code for code in page.codes if "<" not in code and code.startswith("aw ")}:
            verb, values = _given(line)
            assert verb == "settings" and set(values) <= {"name", "value", "reset"}
            assert kept.row_of(values["name"]) is not None
        assert _given("aw settings vm_cores --reset")[1] == {"name": "vm_cores", "reset": True}
        assert held not in page.copies
        for form in (code for code in page.codes if "<" in code):
            with pytest.raises(parse.Refused):
                parse.read(shlex.split(form)[1:])
        ran = await shown.post("/operations/logs", {"job": JOB})
        assert ran.status_code == 200 and f"aw logs {JOB}" in _read(ran.text).codes
        assert f"aw logs {JOB}" in _read(ran.text).copies
        assert _given(f"aw logs {JOB}") == ("logs", {"job": JOB}) and shown.asked[-1] == ("logs", {"job": JOB})
        read = (await shown.post("/operations/logs", {"job": JOB}, SCRIPTED)).json()
        assert read["ran"] == f"aw logs {JOB}" and read["whole"] is True and JOB in read["answer"]
        filled = (await shown.post("/operations/deploy/line", {"names": "alpha\nbeta", "request_id": ""})).json()
        assert filled == {"line": "aw deploy alpha beta", "whole": True}
        assert _given(filled["line"]) == ("deploy", {"names": ["alpha", "beta"]})
        masked = (await shown.post("/operations/deploy/line", {"set": f"github_token={TOKEN_VALUE}"})).json()
        assert masked["whole"] is False and TOKEN_VALUE not in masked["line"]
        typed = (await shown.post("/operations/deploy/line", {"set": "vm_ssh_public_keys=ssh-ed25519 AAAA me"})).json()
        assert typed["whole"] is False and "ssh-ed25519" not in typed["line"]
        listed = _read((await shown.get("/operations")).text)
        assert listed.copies and all(operations.whole(_given(line)[0], {}, line) for line in listed.copies)


@pytest.mark.anyio
async def test_settings_are_read_and_changed_through_the_api_as_the_session_s_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _shown(tmp_path) as shown:
        opened = await shown.get("/settings")
        assert opened.status_code == 200
        drawn = _read(opened.text)
        assert len(set(drawn.requests)) == len(drawn.requests) == drawn.asking == drawn.forms - 1 > 1
        marks = {name: said.split(" · ") for (_, name), said in drawn.said.items()}
        assert marks["vm_cores"][0] == marks["agents_vm_cap"][0] == "default"
        assert "a change waits for your passkey" in set(marks["agents_vm_cap"]) - set(marks["vm_cores"])
        fleet_wide = {row.group for row in registry.rows() if kept.row_of(row.name) is row and not row.secret}
        assert set(fleetwide.GROUPS) == fleet_wide
        assert {heading for heading, _ in drawn.said} == {fleetwide.GROUPS[group] for group in fleet_wide}
        assert all(group.label == fleetwide.GROUPS[group.role] for group in fleetwide.groups({}))
        named = {name for _, name in _read((await shown.get("/settings?q=VM_Cores")).text).said}
        assert "vm_cores" in named and "vm_user" not in named
        long = await shown.get("/settings?q=" + "x" * 200)
        assert long.status_code == 200 and _read(long.text).values["q"] == "x" * fleetwide.FIND_MOST
        assert not _read(long.text).said and "x" * fleetwide.FIND_MOST not in await shown.dumped()
        answer = await shown.post("/settings", {"name": "vm_cores", "value": "6", "do": "set", "request_id": "c" * 32})
        assert answer.status_code == 303 and answer.headers["location"] == "/settings#vm_cores"
        set_now = {name: said for (_, name), said in _read((await shown.get("/settings")).text).said.items()}
        assert set_now["vm_cores"].split(" · ")[0] == "set on the controller"
        changed = _read((await shown.get("/settings?changed=1")).text).said
        assert [name for _, name in changed] == ["vm_cores"]
        listed = {"name": "agents_vm_cap", "value": "9", "do": "set", "request_id": "d" * 32}
        waits = await shown.post("/settings", listed)
        assert waits.status_code == 202 and fleetwide.WAITS in _words(waits.text) and 'value="9"' not in waits.text
        scripted = await shown.post("/settings", listed, SCRIPTED)
        assert scripted.status_code == 202 and approvals._ID.fullmatch(scripted.json()["approval"])
        secret = {"name": "vm_user", "value": TOKEN_VALUE, "do": "set", "request_id": "e" * 32}
        refused = await shown.post("/settings", secret)
        assert refused.status_code == 422 and TOKEN_VALUE not in refused.text
        assert "vm_user: that value has the shape of a secret" in _words(refused.text)
        assert (await shown.post("/settings", {**secret, "name": "vault_key_file"})).status_code == 400
        assert (await shown.post("/settings", secret, {**FORM, "origin": "https://evil.example"})).status_code == 403
        assert (await shown.client.get("/settings", headers=FORWARDED)).status_code == 303
        saved = {"name": "vm_cores", "value": "7", "do": "set", "request_id": "9" * 32}
        assert (await shown.post("/settings", saved, SCRIPTED)).json() == {"go": "/settings#vm_cores"}
        rows = await shown.opened.read(lambda connection: connection.execute("SELECT name FROM settings").fetchall())
        assert rows == [("vm_cores",)]
        dispatch = shown.page.api.dispatch

        async def unread(request: api.Request, caller: api.Caller) -> dict[str, object]:
            refused = {"error": shown.page.api.error("internal")}
            return refused if request.method == kept.SHOWN else await dispatch(request, caller)

        monkeypatch.setattr(shown.page.api, "dispatch", unread)
        failed = await shown.get("/settings")
        assert failed.status_code == 503 and "vm_cores" not in _words(failed.text) and not _read(failed.text).forms
        assert str(shown.page.api.error("internal")["message"]) in _words(failed.text)


@pytest.mark.anyio
async def test_hosts_say_each_host_s_room_storage_and_template_with_the_age_of_their_document(tmp_path: Path) -> None:
    async with _shown(tmp_path) as shown:
        answer = await shown.get("/hosts")
        assert answer.status_code == 200
        text, drawn = _words(answer.text), _read(answer.text)
        assert ["2 m" in drawn.ages[host] for host in ("pve", "nuc")] == [True, True]
        numbers = {key: re.findall(r"[0-9.]+", said) for key, said in drawn.said.items()}
        assert numbers["pve", "Machines"] == ["2", "1", "4"] and numbers["pve", "CPU"] == ["12", "25"]
        assert numbers["pve", "Memory"] == ["8.0", "48"] and "GiB" in drawn.said["pve", "Memory"]
        assert ("nuc", "CPU and memory") in drawn.said and ("nuc", "CPU") not in drawn.said
        rooms = capacity.rooms(_status())
        largest = {host: (room.read, room.largest_threads, room.largest_memory) for host, room in rooms.items()}
        assert largest == {"pve": (True, 8, 32 * GIB), "nuc": (False, 0, 0)}
        kept = capacity.stored(_status())
        rows = kept["pve"].storages
        assert [row.storage for row in rows] == ["local-lvm", f"{PRINTED} shared"] and not kept["nuc"].storages
        meters = {label: drawn.meters["pve", f"Storage {row.storage} on {row.node}"] for label, row in enumerate(rows)}
        assert meters == {label: str(round(100 * row.used / row.total)) for label, row in enumerate(rows)}
        template, built = kept["pve"].template, numbers["pve", "Template"][-1]
        assert template is not None and template.built is not None and built == str(int(NOW - template.built) // 86400)
        assert model.ago(NOW - template.built) != _status()["hosts"]["pve"]["report"]["template"]["built_ago"]
        assert (kept["pve"].others, kept["nuc"].others, ("nuc", "Template") in drawn.said) == (4, None, False)
        assert WARM.search(text) is None
        assert "aw init --address <address> --host <host>" in text and not drawn.copies
        vast = _status()
        vast["hosts"]["nuc"]["report"]["capacity"] = [
            {**row, "cpu": 1e308, "memory_used": 1.7e308} for row in _nodes(("nuc", 2, 1))
        ]
        shown.answers["status"] = vast
        held = await shown.get("/hosts")
        meters = _read(held.text).meters
        assert held.status_code == 200 and [meters["nuc", label] for label in ("CPU", "Memory")] == ["100", "100"]
        shown.answers["status"] = api.Refused("internal")
        assert (await shown.get("/hosts")).status_code == 503


@pytest.mark.anyio
async def test_credentials_say_what_the_newest_status_read_and_github_renewal_said_never_a_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each host's audit token is read where its newest document was, refused where Proxmox refused the token there or
    in a read failed since, else not checked; GitHub's login ends when the newest renewal said, a real one's and eight
    quiet ones' after it, read from their jobs' events, and is not checked where gh's date is no real date; every other
    credential, the hosts' change tokens among them, is not checked."""
    hub, keys = test_control_github.stood_in(tmp_path, monkeypatch), test_control_github.Keys()
    folder, ran = tmp_path / "renewal", [str(each) * 16 for each in range(1, 10)]
    await test_control_github._signed_in(folder, hub, keys, [])
    (folder / "jobs" / test_control_github.JOB).rename(folder / "jobs" / ran[0])
    unopted, none = test_control_github._opted(False), test_control_github._given([])
    quiet = github.Renew(opted=unopted, gh=str(hub.gh), machines=none)
    for each in ran[1:]:
        async with test_control_github._context(folder, keys) as ctx:
            assert await quiet(ctx) == "succeeded"
        assert test_control_github._events(folder)[-1]["data"]["refreshed"] is False
        (folder / "jobs" / test_control_github.JOB).rename(folder / "jobs" / each)
    refused = status_read.unread(f"{model.TOKEN_REFUSED}: 401 authentication failure")
    status = _status()
    status["hosts"]["nuc"] = {"read_job": JOB, "read_at": NOW - 60, "report": refused}
    status["hosts"]["box"] = {"read_job": JOB, "read_at": NOW - 60, "report": status_read.unread("not read: down")}
    status["failed"] = {"read_job": "9" * 16, "ended_at": NOW - 30, "hosts": {"lab": refused}}
    row = "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at)"
    row += " VALUES (?, ?, ?, ?, '{}', 0, ?)"
    rows = [(job, names.RENEW_GITHUB, "succeeded", job * 2, at) for at, job in enumerate(ran, 1)]
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(lambda connection: connection.executemany(row, rows))
        renewed = await listing.renewal(opened, folder / "jobs")()
    said = fleetwide.health({"result": status}, renewed)
    held = Names(frozenset({key_store.GITHUB_LOGIN}))
    made = fleetwide.credentials(held, ["box", "lab", "nuc", "pve"], False, said, now=NOW)
    assert set(fleetwide.LABELS) == {one.name for one in made} and all(one.host in one.label for one in made)
    health = {one.entry: (one.health.state, one.health.at) for one in made}
    assert health["audit_token@pve"] == (fleetwide.READ, NOW - 120)
    assert health["audit_token@nuc"] == (fleetwide.REFUSED, NOW - 60)
    assert health["audit_token@lab"] == (fleetwide.REFUSED, NOW - 30)
    unchecked = {entry for entry, (state, at) in health.items() if state == fleetwide.UNCHECKED and at is None}
    assert unchecked == set(health) - {"audit_token@pve", "audit_token@nuc", "audit_token@lab", key_store.GITHUB_LOGIN}
    assert {"audit_token@box", "token@pve", "github_token", "anthropic_api_key"} <= unchecked
    ends = [one.health for one in made if one.entry == key_store.GITHUB_LOGIN]
    assert [one.state for one in ends] == [fleetwide.ENDS] and renewed is not None
    expires = keys.kept[key_store.GITHUB_EXPIRES]
    assert ends[0].ends == pytest.approx(datetime.fromisoformat(expires).timestamp(), abs=1)
    assert ends[0].at == renewed.said_at and renewed.expires == expires
    assert all(value not in repr(made) for value in keys.kept.values())
    unreal = fleetwide.health({"result": status}, listing.Renewal("2026-02-30T10:00:00Z", NOW))
    assert unreal[key_store.GITHUB_LOGIN] == fleetwide.Health()


LOGIN = key_store.GITHUB_LOGIN
REFUSED, OLD = listing.Renewal("", NOW - 30, refused=True), listing.Renewal("1970-02-01T00:00:00Z", NOW - 30)
BOTH = [fleetwide.TEST, fleetwide.SIGN_IN]
SIGN_INS = (
    # what the key holder keeps and GitHub refused, what a job last said (REFUSED: a check's, which keeps nothing) ->
    # the pill, the row's forms in turn
    ((), (), None, ("Not set", ""), [fleetwide.SIGN_IN]),
    ((), (), REFUSED, ("Not set", ""), [fleetwide.SIGN_IN]),
    ((LOGIN,), (), None, ("Not checked", ""), BOTH),
    ((LOGIN,), (), REFUSED, ("Refused", "bad"), BOTH),
    ((LOGIN,), (), OLD, ("Working", "ok"), BOTH),
    ((LOGIN,), (LOGIN,), None, ("Refused", "bad"), BOTH),
    ((LOGIN,), (LOGIN,), OLD, ("Refused", "bad"), BOTH),
)


@pytest.mark.anyio
@pytest.mark.parametrize(("held", "refused", "last", "pill", "forms"), SIGN_INS)
async def test_the_github_row_says_what_the_key_holder_keeps_and_signs_the_controller_in_with_no_vm(
    tmp_path: Path,
    held: Sequence[str],
    refused: Sequence[str],
    last: listing.Renewal | None,
    pill: tuple[str, str],
    forms: Sequence[str],
) -> None:
    """Card L8: GitHub's row is there with no login kept, and its Sign in starts the renewal's sign-in, no VM named,
    and goes to its run, which shows the code. It stands beside Test where the login is missing or GitHub refuses it,
    and as Sign in again under Details where GitHub takes it. Refused is the key holder's word or the newest
    check's (review L8-2's M1: a Test GitHub refused left a green Set)."""
    async with _shown(tmp_path, held, refused) as shown:
        shown.renewals += [last] if last is not None else []
        page = await shown.get("/credentials")
        row = _credentials(page.text)[LOGIN]
        assert row.pill == pill and row.forms == [("/credentials", do) for do in forms]
        assert ("Sign in again" in page.text) is (bool(held) and pill[0] != "Refused")
        asked = {"name": LOGIN, "value": "", "do": fleetwide.SIGN_IN, "request_id": "7" * 32}
        went = await shown.post("/credentials", asked)
        assert (went.status_code, went.headers["location"]) == (303, f"/runs/{JOB}")
        assert shown.asked[-1] == (names.RENEW_GITHUB, {"signin": True, "request_id": "7" * 32})
        ids = re.findall(r'name="request_id" value="([0-9a-f]{32})"', page.text)
        assert len(set(ids)) >= len(set(forms))
        shown.answers[names.RENEW_GITHUB] = api.Refused("internal")
        said = await shown.post("/credentials", {**asked, "request_id": "6" * 32})
        assert said.status_code == 422 and str(shown.page.api.error("internal")["message"]) in _words(said.text)
        assert "Open that run" not in said.text
        held = {"holder": "a" * 16, "resource": github.LOCK, "kind": names.RENEW_GITHUB}
        shown.answers[names.RENEW_GITHUB] = api.Refused("lock.held", **held)
        said = await shown.post("/credentials", {**asked, "request_id": "5" * 32})
        assert said.status_code == 422 and f'<a href="/runs/{"a" * 16}">Open that run</a>' in said.text


@pytest.mark.anyio
async def test_a_check_github_refused_stands_until_a_sign_in_a_refresh_or_a_check_that_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L8: each job's word on GitHub's login, read from its own events though a refused check fails. Review L8-2's
    M1: the renewal five minutes after a Test GitHub refused found nothing to refresh, asked GitHub nothing, and
    Credentials said Working over a dead login. However many such renewals follow, the newest check's word stands."""
    hub, keys = test_control_github.stood_in(tmp_path, monkeypatch), test_control_github.Keys()
    monkeypatch.setattr(main.Context, "settings", lambda self: {})
    jobs_at, ran = tmp_path / "jobs", 0
    row = "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) VALUES (?, ?, ?, ?, ?, 0, ?)"

    async def ends(opened: store.Store, answer: Exception | None = None, **arguments: bool) -> listing.Renewal:
        nonlocal ran
        ran += 1
        job, state = f"{ran:016d}", "succeeded"
        check = github_check.Checker(test_control_github._Asked(answer), hub.now)
        work = github.Renew(gh=str(hub.gh), machines=test_control_github._given([]), check=check)
        async with test_control_github._context(tmp_path, keys, **arguments) as ctx:
            try:
                assert await work(ctx) == state
            except github.SignInAgain:
                state = "failed"
        (jobs_at / test_control_github.JOB).rename(jobs_at / job)
        given = (job, names.RENEW_GITHUB, state, job * 2, json.dumps(arguments), ran)
        await opened.write(lambda connection: connection.execute(row, given))
        said = await listing.renewal(opened, jobs_at)()
        assert said is not None and said.expires == keys.kept[key_store.GITHUB_EXPIRES]
        return said

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        assert not (await ends(opened, signin=True)).refused
        assert not (await ends(opened, check=True)).refused
        refused = await ends(opened, Denied("GET /user"), check=True)
        said = fleetwide.health({}, refused)[LOGIN]
        assert refused.refused and (said.state, said.at) == (fleetwide.REFUSED, refused.said_at)
        for _ in range(listing.RENEWALS_MOST + 1):
            assert await ends(opened) == refused
        assert not (await ends(opened, check=True)).refused
        for _ in range(listing.RENEWALS_MOST + 1):
            assert not (await ends(opened)).refused
        for arguments, later in (({"signin": True}, 3600), ({}, test_control_github.LIFE)):
            assert (await ends(opened, Denied("GET /user"), check=True)).refused
            hub.at(hub.now() + later)
            assert not (await ends(opened, **arguments)).refused


OWN_ENTRIES = ("fleet_ssh_key", "probe_key", "hop_key", "github_app_key", "audit_token@pve", "vault_key", "token@pve")


@pytest.mark.anyio
async def test_a_credential_is_said_set_or_not_never_its_value_and_a_new_one_goes_to_the_key_holder_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A secret is replaced only behind a passkey's approval of its entry: the value is sent once it is approved, at
    the repeat that spends it, and kept in no table of the service's (review 576's H1); one of another kind than its
    entry's is said not taken before the approval is spent, and one with no approved approval makes none (L21j). Each
    row's pill says what a job said of it, else whether it is kept; its Test posts the method its road dispatches and
    its Remove asks secret.remove's approval, each drawn only where the caller may ask it (and, for Remove, put); any
    other name's removal is refused before an approval is made (S10)."""
    kept_names = ["github_token", "token@pve", "anthropic_api_key", key_store.GITHUB_LOGIN, "audit_token@box"]
    async with _shown(tmp_path, kept_names) as shown:
        page = await shown.get("/credentials")
        text = _words(page.text)
        rows = _credentials(page.text)
        pills = {entry: row.pill for entry, row in rows.items()}
        assert pills["github_token"] == ("Set", "ok") and pills["tailscale_auth_key"] == ("Not set", "")
        assert pills["token@pve"] == ("Set", "ok") and pills["token@nuc"] == ("Not set", "")
        assert fleetwide.HOST_TOKEN in text and pills[key_store.GITHUB_LOGIN] == ("Not checked", "")
        read_at = datetime.fromtimestamp(NOW - 120, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert (pills["audit_token@pve"], rows["audit_token@pve"].checked) == (("Working", "ok"), model.ago(120))
        assert rows["audit_token@pve"].at == read_at
        assert (rows["github_token"].checked, rows["github_token"].at) == (fleetwide.NOT_CHECKED, "")
        tests = {entry for entry, row in rows.items() if ("/refresh", "") in row.forms}
        assert tests == {"audit_token@nuc", "audit_token@pve"}
        assert [entry for entry, row in rows.items() if ("/credentials", fleetwide.TEST) in row.forms] == [
            key_store.GITHUB_LOGIN
        ]
        removes = {entry for entry, row in rows.items() if ("/credentials", fleetwide.REMOVE) in row.forms}
        assert removes == {"anthropic_api_key"} and rows["anthropic_api_key"].opens == rows["anthropic_api_key"].dialogs
        assert rows["anthropic_api_key"].opens and rows["anthropic_api_key"].value
        status, ends = _status(), datetime.fromtimestamp(NOW + 8 * 3600, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        status["hosts"]["nuc"]["report"] = status_read.unread(f"{model.TOKEN_REFUSED}: 401 authentication failure")
        status["hosts"]["box"] = {"read_job": JOB, "read_at": NOW - 60, "report": status_read.unread("not read: down")}
        shown.answers["status"] = status
        shown.renewals.append(listing.Renewal(ends, NOW - 30))
        pills = {entry: row.pill for entry, row in _credentials((await shown.get("/credentials")).text).items()}
        assert pills["audit_token@nuc"] == ("Refused", "bad") and pills["audit_token@box"] == ("Not checked", "")
        # test: an end hours away is the controller's own renewal to make, never a warning (review B8-1).
        assert pills[key_store.GITHUB_LOGIN] == ("Working", "ok")
        shown.renewals.append(listing.Renewal("1970-01-01T00:00:00Z", NOW - 30))
        pills = {entry: row.pill for entry, row in _credentials((await shown.get("/credentials")).text).items()}
        assert pills[key_store.GITHUB_LOGIN] == ("Ended", "bad")
        shown.answers["status"] = _status()
        refreshed = await shown.post("/refresh", {})
        assert (refreshed.status_code, refreshed.headers["location"]) == (303, f"/runs/{JOB}")
        assert shown.asked[-1] == (status_read.REFRESH, {})
        renew = {"name": key_store.GITHUB_LOGIN, "value": "", "do": fleetwide.TEST, "request_id": "9" * 32}
        renewed = await shown.post("/credentials", renew)
        assert (renewed.status_code, renewed.headers["location"]) == (303, f"/runs/{JOB}")
        # test: GitHub is asked whether it takes the login, never a renewal, which read its expiry alone (finding F14).
        assert shown.asked[-1] == (names.RENEW_GITHUB, {github.CHECK: True, "request_id": "9" * 32})
        assert _read(page.text).names == {"name", "value", "do", "request_id"} and 'value="token@pve"' not in page.text
        assert re.search(r'<input type="password" name="value"[^>]* required>', page.text)
        ask = {"name": "github_token", "value": "", "do": "ask", "request_id": "2" * 32}
        asked = await shown.post("/credentials", ask, SCRIPTED)
        assert asked.status_code == 202 and approvals._ID.fullmatch(approval := asked.json()["approval"])
        given = {**ask, "value": TOKEN_VALUE, "do": "set"}
        assert (await shown.post("/credentials", {**ask, "value": TOKEN_VALUE})).status_code == 400
        unasked = await shown.post("/credentials", {**given, "request_id": "8" * 32}, SCRIPTED)
        made = await shown.opened.read(lambda connection: connection.execute("SELECT id FROM approvals").fetchall())
        early = await shown.post("/credentials", given, SCRIPTED)
        refusal = {"said": fleetwide.UNAPPROVED.format(said=fleetwide.UNASKED)}
        assert unasked.status_code == early.status_code == 409 and unasked.json() == early.json() == refusal
        assert made == [(approval,)] and shown.keys.put_ == [] and TOKEN_VALUE not in early.text
        await shown.approve(approval)
        replaced = await shown.post("/credentials", given, SCRIPTED)
        assert replaced.json() == {"said": fleetwide.TAKEN.format(name="github_token"), "kept": "github_token"}
        assert shown.keys.put_ == [("github_token", TOKEN_VALUE)]
        spent = await shown.post("/credentials", given, SCRIPTED)
        assert spent.status_code == 409 and len(shown.keys.put_) == 1
        other = {**ask, "request_id": "4" * 32}
        await shown.approve((await shown.post("/credentials", other, SCRIPTED)).json()["approval"])
        other_set = {**other, "name": "tailscale_auth_key", "value": TOKEN_VALUE, "do": "set"}
        elsewhere = await shown.post("/credentials", other_set)
        assert elsewhere.status_code == 409 and len(shown.keys.put_) == 1
        assert [said[1:] for said in shown.acts] == [(PUT, ADMITTED, "github_token")]
        assert TOKEN_VALUE not in await shown.dumped() and "github_token" in await shown.dumped()
        assert all(TOKEN_VALUE not in repr(said) for said in shown.acts)
        shown.keys.refuse = "secret.value"
        again = {**ask, "request_id": "3" * 32}
        await shown.approve((await shown.post("/credentials", again, SCRIPTED)).json()["approval"])
        refused = await shown.post("/credentials", {**again, "value": TOKEN_VALUE, "do": "set"})
        assert refused.status_code == 422 and TOKEN_VALUE not in refused.text
        assert shown.acts[-1][1:] == (PUT, "secret.value", None)
        unfit = {**ask, "request_id": "6" * 32}
        await shown.approve((await shown.post("/credentials", unfit, SCRIPTED)).json()["approval"])
        acts = len(shown.acts)
        mistyped = await shown.post("/credentials", {**unfit, "value": "two words", "do": "set"}, SCRIPTED)
        assert (mistyped.status_code, len(shown.acts)) == (422, acts) and "two words" not in mistyped.text
        kept = await shown.post("/credentials", {**unfit, "value": TOKEN_VALUE, "do": "set"}, SCRIPTED)
        assert kept.status_code == 422 and shown.acts[-1][1:] == (PUT, "secret.value", None) and len(shown.acts) > acts
        for entry in OWN_ENTRIES:
            assert (await shown.post("/credentials", {**ask, "name": entry})).status_code == 400, entry
            assert (await shown.post("/credentials", {**given, "name": entry})).status_code == 400, entry
        direct = {**FORWARDED, **ORIGIN, "content-type": "application/json", **shown.cookie}
        body = json.dumps({"name": "fleet_ssh_key", "request_id": "5" * 32})
        called = await shown.client.post(f"/call/{credentials.REPLACE}", content=body, headers=direct)
        assert called.json()["error"]["code"] == api.ARGUMENTS and "approval" not in called.text
        assert len(shown.keys.put_) == 1
        approvals_made = "SELECT count(*) FROM approvals"
        before = await shown.opened.read(lambda connection: connection.execute(approvals_made).fetchone())
        remove = {"name": "github_token", "value": "", "do": fleetwide.REMOVE, "request_id": "a" * 32}
        kept_one = await shown.post("/credentials", remove, SCRIPTED)
        after = await shown.opened.read(lambda connection: connection.execute(approvals_made).fetchone())
        assert kept_one.status_code == 422 and before == after and shown.keys.removed == []
        remove = {**remove, "name": "anthropic_api_key", "request_id": "d" * 32}
        unscripted = await shown.post("/credentials", {**remove, "request_id": "b" * 32})
        assert unscripted.status_code == 202 and shown.keys.removed == []
        asked = await shown.post("/credentials", remove, SCRIPTED)
        assert asked.status_code == 202 and shown.keys.removed == []
        await shown.approve(asked.json()["approval"])
        removed = await shown.post("/credentials", remove, SCRIPTED)
        assert removed.json() == {"go": "/credentials#anthropic_api_key"}
        assert shown.keys.removed == ["anthropic_api_key"]
        shown.answers["status"] = api.Refused("internal")
        unread = await shown.get("/credentials")
        assert unread.status_code == 503 and "The hosts were not read" in _words(unread.text)
        assert _credentials(unread.text)["github_token"].pill == ("Set", "ok")
        _narrowed(shown, monkeypatch, lambda caller: dataclasses.replace(caller, device="editor1"))
        editor = await shown.get("/credentials")
        assert not any(row.value or row.opens or row.dialogs for row in _credentials(editor.text).values())
        assert (await shown.post("/credentials", given)).status_code == 403
        assert (await shown.post("/credentials", {**remove, "request_id": "c" * 32})).status_code == 403
        assert len(shown.keys.put_) == 1 and shown.keys.removed == ["anthropic_api_key"]
        monkeypatch.undo()
        _narrowed(shown, monkeypatch, lambda caller: dataclasses.replace(caller, review=admission.REVIEWING))
        reviewing = _credentials((await shown.get("/credentials")).text)
        assert reviewing and not any(row.value or row.forms or row.opens for row in reviewing.values())
        monkeypatch.undo()
        shown.answers["status"] = _status()
        offered = set(fleetwide.OFFERED)
        _narrowed(
            shown,
            monkeypatch,
            lambda caller: dataclasses.replace(caller, device="phone1", methods=caller.methods - offered),
        )
        unoffered = _credentials((await shown.get("/credentials")).text)
        assert "audit_token@pve" in unoffered and not any(row.forms or row.opens for row in unoffered.values())
    (tmp_path / "unsaid").mkdir()
    async with _shown(tmp_path / "unsaid") as shown:
        silent = _words((await shown.get("/credentials")).text)
        assert fleetwide.STORE_UNREAD in silent
        shown.renewals.append(listing.Renewal("1970-01-01T00:00:00Z", NOW - 30))
        unkept = _credentials((await shown.get("/credentials")).text)
        assert unkept["github_token"].pill == ("Not known", "warn")
        # test: a login a renewal said of but the key holder is not known to keep has no Test (review S10-1).
        assert unkept[key_store.GITHUB_LOGIN].forms == []


@pytest.mark.anyio
async def test_a_generated_form_is_posted_through_the_api_a_job_goes_to_its_run_and_an_approval_waits(
    tmp_path: Path,
) -> None:
    async with _shown(tmp_path) as shown:
        listed = _words((await shown.get("/operations")).text)
        assert "deploy may wait for your passkey" in listed and "logs" in listed and "settings.set" in listed
        assert "logs may wait" not in listed
        shown.answers["deploy"] = {"id": JOB}
        started = await shown.post("/operations/deploy", {"names": "alpha\nbeta", "cores": "4", "request_id": "f" * 32})
        assert started.status_code == 303 and started.headers["location"] == f"/runs/{JOB}"
        assert shown.asked[-1] == ("deploy", {"names": ["alpha", "beta"], "cores": "4", "request_id": "f" * 32})
        waiting = api.Refused(approvals.REQUIRED, approval="0" * 32, link="l", operation="o", digest="d")
        shown.answers["deploy"] = waiting
        body = {"names": "alpha", "set": f"github_token={TOKEN_VALUE}", "request_id": "1" * 32}
        held = await shown.post("/operations/deploy", body)
        assert held.status_code == 202 and TOKEN_VALUE not in held.text and operations.WAITS in _words(held.text)
        assert (await shown.post("/operations/deploy", body, SCRIPTED)).json()["approval"] == "0" * 32
        shown.answers["deploy"] = api.Refused("internal")
        assert (await shown.post("/operations/deploy", body)).status_code == 422
        assert (await shown.post("/operations/deploy", {**body, "nothing": "x"})).status_code == 400
        assert (await shown.post("/operations/deploy", {"names": "alpha"})).status_code == 400


def test_a_line_from_values_the_service_holds_says_a_public_setting_whole_and_masks_every_other() -> None:
    public = {row.name for row in registry.rows() if row.public}
    assert public == {"vm_ssh_public_keys", "proxmox_node"}
    assert all(not row.secret for row in registry.rows() if row.public)
    given = {"names": ["alpha"], "set": ["proxmox_node=pve", "vm_ssh_public_keys=ssh-ed25519 AAAA me"]}
    whole = shlex.join(["aw", "deploy", "alpha", *(word for one in given["set"] for word in ("--set", one))])
    assert operations.line("deploy", given, held=True) == whole
    assert _given(whole) == ("deploy", given)
    assert "<name>=<value>" in operations.line("deploy", given)
    other = {**given, "set": ["vm_user=dev"]}
    assert "vm_user" not in operations.line("deploy", other, held=True)
    with pytest.raises(ValueError, match="never public"):
        registry.Row("x", "str", (), "", "global", "fleet", "common", "x", secret=True, public=True)
    assert re.fullmatch(r"aw code <name>", operations.form_line("code"))
    assert operations.whole("logs", {"job": JOB}, f"aw logs {JOB}")
    assert not operations.whole("logs", {"job": JOB}, "aw logs " + "e" * 16)
