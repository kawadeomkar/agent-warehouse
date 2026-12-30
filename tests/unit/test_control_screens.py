"""The fleet's screens, lib/claude_vm/control/service/page/screens.py (docs/architecture/engine/11-control.md §16.11).

/ and /vm/<host>/<name> are drawn from what the status operation answers the session's caller, through the API's one
dispatch, and from the attention list's items that no document said. Each host's group and each machine say how long
ago their document was read and when, amber once the next read is past due, and a warm document is never called
current: a host the newest read did not read says so, with that read's own lines, a newer read that failed is said
beside the older documents, and no state is drawn without its age. Every value a machine or Proxmox supplied is one line
of plain text that the template engine escapes; a command is shown as said and offered with Copy only where it is an aw
line the one check reads and the printer writes the same, and the Claude app's link is a constant, never a URL a machine
printed. The status operation is a stand-in answering in its shape (L21b's `status_read.shown`), driven in the test's
own process.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import re
import shlex
import urllib.parse
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, cast

import httpx2
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from starlette.applications import Starlette
from starlette.routing import BaseRoute, Match

from claude_vm.cli import parse, status_inputs
from claude_vm.control import names
from claude_vm.control.job import status_read
from claude_vm.control.service import admission, api, approvals, attention, main, store
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import ceremony, screens, session
from claude_vm.schema import printer
from claude_vm.text import one_line

NOW = 1_000_000
NAME = "control.stand-in.ts.net"
PHONE = "100.64.0.7"
STRANGER = "100.64.0.9"
JOB = "3f9a0c1e7b2d4a58"
OLDER = "0a1b2c3d4e5f6071"
FAILED = "9e8d7c6b5a493827"
GIB = 1 << 30
RUNNING = {"LoadState": "loaded", "ActiveState": "active", "SubState": "running"}
WAITS = {"LoadState": "loaded", "ActiveState": "inactive", "SubState": "dead"}
SIGNED_IN = {"installed": True, "login_stored": True, "remote_control_wanted": True, "service": RUNNING}
SIGNED_OUT = {
    "installed": True,
    "remote_control_wanted": True,
    "service": WAITS,
    "path_unit": {"ActiveState": "active"},
}
GITHUB = {"installed": True, "readable": True, "signed_in": True, "account": "octo"}
TAILNET = {"enabled": True, "case": "Running"}
STOPPED_RC = {"installed": True, "login_stored": True, "remote_control_wanted": True, "service": WAITS}
LOGIN = status_inputs._commands("beta", "pve")["claude_login"]
START = printer.line("deploy", {"names": ["app"]}, refused=False, host_flag="pve")
UNREAD = "not read: it took longer than 120 s"
REPAIR = status_inputs.lines("")["repair"].replace(str(printer.PLACEHOLDER), "alpha")
EVIL = "https://evil.example/claim"
WARM = re.compile(r"\b(current|currently|live|up to date|up-to-date)\b", re.IGNORECASE)


def _vm(name: str, vmid: int, claude: Mapping[str, object] = SIGNED_IN, state: str = "running") -> dict[str, Any]:
    ssh = {"claude": dict(claude), "github": GITHUB, "tailscale": TAILNET} if state == "running" else None
    return {
        "name": name,
        "vmid": vmid,
        "kind": "vm",
        "state": state,
        "status": state,
        "vcpus": 4,
        "maxmem": 8 * GIB,
        "maxdisk": 64 * GIB,
        "needs_ssh": state == "running",
        "ssh": ssh,
    }


def _item(level: str, vm: str | None, text: str, command: str = "") -> dict[str, Any]:
    return {"level": level, "vm": vm, "source": "status", "subject": vm, "text": text, "command": command}


def _report(vms: list[dict[str, Any]], items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "exit": 0,
        "live": True,
        "title": "agent-warehouse  now · live",
        "proxmox": {"nodes": ["pve"]},
        "vms": vms,
        "attention": items or [],
        "counts": {"unread": 0, "problem": 0, "todo": 0},
        "now": NOW,
    }


def _fleet() -> dict[str, Any]:
    beta = _vm("beta", 102, SIGNED_OUT)
    beta["ssh"]["claude"]["url"] = EVIL
    pve = _report(
        [_vm("alpha", 101), beta, _vm("app", 103, state="stopped")],
        [
            _item("problem", "beta", "Claude is not signed in, so Remote Control is off", LOGIN),
            _item("todo", "app", "app is stopped", START),
            _item("todo", "beta", f"open {EVIL} to finish", EVIL),
            _item("todo", "storage1", "storage1 is 91% full"),
        ],
    )
    return {
        "now": NOW,
        "read_job": JOB,
        "hosts": {
            "pve": {"read_job": JOB, "read_at": NOW - 120, "report": pve},
            "nuc": {"read_job": OLDER, "read_at": NOW - 7200, "report": _report([_vm("web", 201, STOPPED_RC)])},
        },
        "failed": None,
    }


VMIDS = {"alpha": 101, "beta": 102, "app": 103, "web": 201}


class Standing(main.Unopened):
    """The fleet as _fleet's documents say it, the browser job's (tests/browser/served.py): its two hosts, and of the
    machines a request names those it holds (VMIDS), by their VM IDs, as the service's own fleet finds them
    (service/opened.py's Fleet.machines)."""

    async def hosts(self) -> tuple[str, ...]:
        return ("nuc", "pve")

    async def machines(self, verb: str, arguments: Mapping[str, object]) -> list[approvals.Machine]:
        named = arguments.get("names")
        given = [str(one) for one in named] if isinstance(named, list) else []
        held = [one for one in given if one in VMIDS]
        return [approvals.Machine(one, f"4a1f0c3e-0000-4000-8000-{VMIDS[one]:012d}", VMIDS[one]) for one in held]


@dataclass
class Listed:
    said: list[attention.Item] = field(default_factory=list)

    async def items(self) -> list[attention.Item]:
        return self.said


@dataclass
class Screens:
    client: httpx2.AsyncClient
    answers: list[object]
    asked: list[api.Caller]
    listed: Listed
    cookie: dict[str, str]
    routes: list[BaseRoute]

    async def page(self, path: str, address: str = PHONE, cookie: bool = True) -> httpx2.Response:
        headers = {"x-forwarded-for": address, "x-forwarded-host": NAME}
        return await self.client.get(path, headers={**headers, **(self.cookie if cookie else {})})


@contextlib.asynccontextmanager
async def _screens(tmp_path: Path, documents: Path | None = None) -> AsyncIterator[Screens]:
    answers: list[object] = [_fleet()]
    asked: list[api.Caller] = []

    async def status(given: Mapping[str, object], caller: api.Caller) -> object:
        asked.append(caller)
        answer = answers[-1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def whois(address: str) -> str | None:
        return {PHONE: "nPHONE1", STRANGER: "nSTRANGER"}.get(address)

    async def rewrite(devices: object) -> None:
        return None

    async def act(*said: object) -> None:
        return None

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(
            lambda connection: connection.execute(
                "INSERT INTO devices (name, kind, node, added_at) VALUES ('phone1', 'computer', 'nPHONE1', 0)"
            )
        )
        made = api.Operation(screens.STATUS, "status", status)
        if documents is not None:
            made = status_read.shown(opened, status_read.Documents(documents), lambda: NOW)
        served = api.Api("3.1.0", (made,))
        admitted = admission.Admission(served, opened, {}, rewrite, clock=lambda: NOW)
        listed = Listed()
        none = cast(Any, None)
        page = page_app.Page(NAME, served, admitted, none, none, act, whois, attention=listed)
        token = await session.opened(opened, "phone1", "nPHONE1", clock=lambda: NOW)
        assert token is not None
        for job, ended in ((OLDER, NOW - 1000), (JOB, NOW - 60)) if documents is not None else ():
            given = json.dumps(status_read.arguments(dict.fromkeys(("nuc", "pve"), {})))
            await opened.write(
                lambda connection, job=job, ended=ended, given=given: connection.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at)"
                    " VALUES (?, ?, 'succeeded', ?, ?, 0, ?)",
                    (job, names.READ_STATUS, job, given, ended),
                )
            )
        transport = httpx2.ASGITransport(app=page_app.application(page))
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
            yield Screens(client, answers, asked, listed, {"cookie": f"{session.COOKIE}={token}"}, _routes(page))


def _routes(page: page_app.Page) -> list[BaseRoute]:
    """Every route of page's application as the service serves it, its passkeys' ceremonies too."""
    app: Any = page_app.application(dataclasses.replace(page, passkeys=cast(Any, object())))
    while not isinstance(app, Starlette):
        app = app.app
    return list(app.routes)


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: set[str] = set()
        self.ids: set[str] = set()
        self.copies: list[str] = []
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        said = dict(attrs)
        if "href" in said and said["href"] is not None:
            self.hrefs.add(said["href"])
        if said.get("data-copy") is not None:
            self.copies.append(str(said["data-copy"]))
        if said.get("id") is not None:
            self.ids.add(str(said["id"]))

    def handle_data(self, data: str) -> None:
        self.text.append(data)


def _read(body: str) -> _Links:
    links = _Links()
    links.feed(body)
    links.close()
    return links


def _strays(body: str, routes: list[BaseRoute]) -> set[str]:
    """Each link of a page that is none of: a path the page's application routes for a GET, matched as Starlette
    matches a request; a file of ceremony.FILES; screens.REMOTE_CONTROL; a fragment naming an element of the page.
    A link that holds what a machine supplied, a URL of its (EVIL) above all, is one of them."""
    said = _read(body)

    def held(href: str) -> bool:
        if href == screens.REMOTE_CONTROL:
            return True
        parts = urllib.parse.urlsplit(href)
        if parts.scheme or parts.netloc or not (parts.path or parts.fragment):
            return False
        if not parts.path:
            return not parts.query and parts.fragment in said.ids
        if parts.path.startswith("/static/"):
            return parts.path.removeprefix("/static/") in ceremony.FILES
        scope = {"type": "http", "path": parts.path, "root_path": "", "method": "GET"}
        return any(route.matches(scope)[0] is Match.FULL for route in routes)

    return {href for href in said.hrefs if not held(href)}


def _words(body: str) -> str:
    return " ".join(" ".join(_read(body).text).split())


class _Marked(HTMLParser):
    """Each host's header on the fleet's page (its machines' count, its age's words, whether old, and its clock), each
    disabled control's words, and each term with its description, every value one line."""

    def __init__(self) -> None:
        super().__init__()
        self.hosts: dict[str, dict[str, object]] = {}
        self.disabled: list[str] = []
        self.terms: list[tuple[str, str]] = []
        self.header: dict[str, object] | None = None
        self.field, self.closing, self.held, self.term = "", "", list[str](), ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        classes = str(given.get("class") or "").split()
        if tag == "header" and "gh" in classes:
            self.header = {}
            return
        field = ""
        if self.header is not None and tag in ("h2", "span", "time"):
            field = {"h2": "host", "time": "clock"}.get(tag, "age" if "age" in classes else "count")
            if field == "age":
                self.header["old"] = "old" in classes
        elif given.get("aria-disabled") == "true":
            field = "disabled"
        elif tag in ("dt", "dd"):
            field = tag
        if field:
            self.field, self.closing, self.held = field, tag, []

    def handle_data(self, data: str) -> None:
        if self.field:
            self.held.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "header" and self.header is not None:
            self.hosts[str(self.header.pop("host"))] = self.header
            self.header = None
        if not self.field or tag != self.closing:
            return
        words = " ".join("".join(self.held).split())
        if self.field == "disabled":
            self.disabled.append(words)
        elif self.field == "dt":
            self.term = words
        elif self.field == "dd":
            self.terms.append((self.term, words))
        elif self.header is not None:
            self.header[self.field] = words
        self.field = ""


def _marked(body: str) -> _Marked:
    marked = _Marked()
    marked.feed(body)
    marked.close()
    return marked


@pytest.mark.anyio
async def test_each_host_s_machines_say_how_long_ago_their_document_was_read_and_a_warm_one_is_never_current(
    tmp_path: Path,
) -> None:
    async with _screens(tmp_path) as shown:
        newest = {host: {"attention": [_item("unread", None, f"{UNREAD} on {host}")]} for host in ("nuc", "pve")}
        shown.listed.said = attention.documented(newest)
        answer = await shown.page("/")
        assert answer.status_code == 200
        text = _words(answer.text)
        missed = f"The newest status read, job {JOB}, did not read nuc: what is shown is from job {OLDER}."
        hosts = _marked(answer.text).hosts
        assert hosts["pve"] == {"count": "3 machines", "age": "Read 2 m ago", "old": False, "clock": "12 Jan 13:44 UTC"}
        assert (hosts["nuc"]["count"], hosts["nuc"]["age"], hosts["nuc"]["old"]) == ("1 machine", "Read 2 h ago", True)
        assert missed in text and f"{UNREAD} on nuc" in text and f"{UNREAD} on pve" not in text
        assert text.count("did not read") == 1 and 'datetime="1970-01-12T13:44:40Z"' in answer.text
        assert (
            answer.text.count('class="age old"') == 1 and 'class="age old" title="job 0a1b2c3d4e5f6071"' in answer.text
        )
        assert (
            WARM.search(text) is None
            and "agent-warehouse  now" not in answer.text
            and "&lt;name&gt;" not in answer.text
        )
        web = (await shown.page("/vm/nuc/web")).text
        one = _words(web)
        assert "On nuc · VM 201 · Read 2 h ago" in one and f"by status read job {OLDER}" in one and missed in one
        assert 'class="age old"' in web and WARM.search(one) is None

        fleet = _fleet()
        fleet["hosts"]["pve"]["read_at"] = None
        fleet["failed"] = {"read_job": FAILED, "ended_at": NOW - 60, "hosts": {}}
        shown.answers.append(fleet)
        answer = await shown.page("/")
        text = _words(answer.text)
        assert (
            f"The newest status read, job {FAILED}, failed 1 m ago: what is shown is from the reads before it." in text
        )
        hosts = _marked(answer.text).hosts
        assert (hosts["pve"]["count"], hosts["pve"]["age"], hosts["nuc"]["age"]) == (
            "3 machines",
            screens.UNSAID,
            "Read 2 h ago",
        )
        assert answer.text.count('class="age old"') == 2 and f"aw logs {FAILED}" in _read(answer.text).copies
        assert WARM.search(text) is None


@pytest.mark.anyio
async def test_a_machine_s_page_holds_its_sign_ins_next_steps_code_line_and_a_constant_claude_app_link(
    tmp_path: Path,
) -> None:
    async with _screens(tmp_path) as shown:
        alpha = (await shown.page("/vm/pve/alpha")).text
        said, words = _read(alpha), _words(alpha)
        assert not _strays(alpha, shown.routes) and screens.REMOTE_CONTROL in said.hrefs
        assert "Claude signed in GitHub octo Tailscale running" in words and "None listed." in words
        assert 'data-s="bad"' not in alpha
        assert said.copies == ["aw code alpha --host pve"]
        assert "4 cores · 8.0 GiB memory · 64 GiB disk" in words

        beta = (await shown.page("/vm/pve/beta")).text
        said, words = _read(beta), _words(beta)
        assert not _strays(beta, shown.routes) and screens.REMOTE_CONTROL not in said.hrefs and EVIL not in said.copies
        assert "Open in the Claude app" in _marked(beta).disabled
        assert "Remote Control: waits for the login" in words and "Claude not signed in" in words
        assert said.copies == [LOGIN, LOGIN, "aw code beta --host pve"] and LOGIN.endswith("--host pve")
        assert f"open {EVIL} to finish" in words and f"<code>{EVIL}</code>" in beta

        web = (await shown.page("/vm/nuc/web")).text
        assert screens.REMOTE_CONTROL not in _read(web).hrefs and "Remote Control: stopped" in _words(web)
        app = (await shown.page("/vm/pve/app")).text
        assert "Claude not read: it is stopped" in _words(app) and 'data-s="bad"' not in app
        assert 'data-s="off"' in app and screens.REMOTE_CONTROL not in _read(app).hrefs

        fleet = _fleet()
        del fleet["hosts"]["nuc"]
        shown.answers.append(fleet)
        whole = (await shown.page("/")).text
        said = _read(whole)
        assert not _strays(whole, shown.routes) and "aw code alpha" in said.copies and START in said.copies
        assert "storage1 is 91% full" in _words(whole) and "did not read" not in _words(whole)
        assert ("Next step", "Claude is not signed in, so Remote Control is off") in _marked(whole).terms


@pytest.mark.anyio
async def test_every_value_a_machine_supplied_reaches_the_page_as_one_escaped_line(tmp_path: Path) -> None:
    async with _screens(tmp_path) as shown:
        odd = _vm('<img src=x onerror="go()">', 7)
        items = [
            _item("problem", "alpha", "<script>alert(1)</script>\nsecond line\x1b[31m red"),
            _item("todo", "alpha", "fix it", "aw deploy alpha; rm -rf ~"),
            _item("todo", "alpha", "configure it", "aw deploy alpha --only configure"),
            _item("problem", "alpha", "not read: it refused this key", status_inputs.ways("alpha", "")["keys"]),
            _item("todo", "alpha", "repair it", REPAIR),
        ]
        shown.answers.append(
            {"now": NOW, "hosts": {"pve": {"read_at": NOW, "report": _report([_vm("alpha", 1), odd], items)}}}
        )
        whole = (await shown.page("/")).text
        assert "<script>alert" not in whole and "&lt;script&gt;alert(1)&lt;/script&gt; second line red" in whole
        assert "<img src=x" not in whole and "&lt;img src=x onerror=&#34;go()&#34;&gt;" in whole
        said = _read(whole)
        assert not _strays(whole, shown.routes)
        # test: finding 33 of card L43: the fleet links All operations, which a Home Screen app has no bar for
        assert {"/vm/pve/alpha", screens.REMOTE_CONTROL, "/new", "/runs", "/operations"} <= said.hrefs
        assert "aw deploy alpha --only configure" in said.copies
        one = (await shown.page("/vm/pve/alpha")).text
        said, keys = _read(one), status_inputs.ways("alpha", "")["keys"]
        assert "aw deploy alpha; rm -rf ~" not in said.copies and "aw deploy alpha; rm -rf ~" in _words(one)
        assert keys in _words(one) and keys not in said.copies and REPAIR in said.copies


@pytest.mark.anyio
async def test_the_screens_read_status_as_the_session_s_caller_and_refuse_anyone_else(tmp_path: Path) -> None:
    async with _screens(tmp_path) as shown:
        assert (await shown.page("/")).status_code == 200 and [c.device for c in shown.asked] == ["phone1"]
        unsigned = await shown.page("/vm/pve/alpha", cookie=False)
        assert (unsigned.status_code, unsigned.headers["location"]) == (303, "/signin")
        assert (await shown.page("/", STRANGER)).status_code == 403
        missing = ["/vm/pve/gone", "/vm/mars/alpha", "/vm/PVE/alpha", "/vm/pve/-alpha"]
        assert [(await shown.page(path)).status_code for path in missing] == [404] * 4
        assert len(shown.asked) == 3
        shown.answers.append(api.Refused("status.set"))
        text = _words((await shown.page("/")).text)
        assert "The controller did not answer what its status reads found: the service failed to answer" in text
        one = await shown.page("/vm/pve/alpha")
        assert one.status_code == 503 and "did not answer what its status reads found" in _words(one.text)


@pytest.mark.anyio
async def test_the_fleet_says_a_read_that_failed_none_read_and_the_attention_list_s_own_items(tmp_path: Path) -> None:
    async with _screens(tmp_path) as shown:
        tried = {"pve": status_read.unread("not read: it took longer than 120 s")}
        shown.answers.append(
            {"now": NOW, "hosts": {}, "failed": {"read_job": FAILED, "ended_at": NOW - 300, "hosts": tried}}
        )
        sealed = attention.Item(
            attention.SEALED, attention.CONTROLLER, attention.line("problem", attention.SEALED_SAID)
        )
        dismissed = attention.Item("jobs.failed", JOB, attention.line("problem", "gone"), dismissed_at=NOW)
        documented = attention.Item("status:0123", "alpha", attention.line("todo", "said by a document"))
        ended = attention.Item("jobs.failed", FAILED, attention.line("problem", "the read's own job item"))
        shown.listed.said = [sealed, dismissed, documented, ended]
        answer = await shown.page("/")
        text, said = _words(answer.text), _read(answer.text)
        assert f"The newest status read, job {FAILED}, failed 5 m ago before any read landed." in text
        assert "pve 0 machines Tried 5 m ago" in text and "not read: it took longer than 120 s" in text
        assert attention.SEALED_SAID in text and "/unlock" in said.hrefs
        assert "gone" not in text and "said by a document" not in text and "the read's own job item" not in text
        assert text.count(f"job {FAILED}") == 1
        shown.listed.said = []
        shown.answers.append({"now": NOW, "read_job": None, "hosts": {}, "failed": None})
        assert screens.NONE_READ in _words((await shown.page("/")).text)


def _document(folder: Path, job: str, host: str, report: Mapping[str, object], read: bool = True) -> None:
    (folder / job).mkdir(parents=True, exist_ok=True)
    body = {"format": status_read.FORMAT, "host": host, "read_at": {} if read else None, "report": report}
    (folder / job / status_read.document(host)).write_text(json.dumps(body))


@pytest.mark.anyio
async def test_a_host_the_newest_read_missed_says_so_with_that_read_s_lines_through_the_status_operation(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "jobs"
    for job, back in ((OLDER, 1000), (JOB, 60)):
        _document(folder, job, "nuc", {**_report([_vm("web", 201)]), "now": NOW - back})
    _document(folder, OLDER, "pve", {**_report([_vm("alpha", 101)]), "now": NOW - 1000})
    _document(folder, JOB, "pve", status_read.unread(UNREAD), read=False)
    async with _screens(tmp_path, folder) as shown:
        shown.listed.said = attention.documented(await status_read.Documents(folder).read(JOB))
        answer = await shown.page("/")
        text = _words(answer.text)
        missed = f"The newest status read, job {JOB}, did not read pve: what is shown is from job {OLDER}."
        assert "nuc 1 machine Read 1 m ago" in text and "pve 1 machine Read 16 m ago" in text
        assert text.count("did not read") == 1 and missed in text and UNREAD in text
        alpha = _words((await shown.page("/vm/pve/alpha")).text)
        assert missed in alpha and f"by status read job {OLDER}" in alpha
        assert WARM.search(text) is None and WARM.search(alpha) is None


NAMED = st.from_regex(r"[a-z][a-z0-9-]{0,12}", fullmatch=True)
HOSTS = st.sampled_from(["", "pve", "nuc"])
PRINTED = st.builds(lambda name, host: sorted(status_inputs._commands(name, host).values()), NAMED, HOSTS).flatmap(
    st.sampled_from
)
# A command and whether it is offered as itself: True for a line the printer writes, False for one with a shell's word
# or a quote added to it, or no string; None where only the one check's reading says.
COMMANDS = st.one_of(
    PRINTED.map(lambda line: (line, True)),
    st.builds(
        lambda line, more: (line + more, False), PRINTED, st.sampled_from(["; rm -rf ~", " $(id)", " && x", "|sh"])
    ),
    st.builds(lambda more, line: (more + line, False), st.sampled_from(["sudo ", "rm -rf ~ ", "x", "'"]), PRINTED),
    st.builds(lambda line, at: (f"{line[:at]}'{line[at:]}", False), PRINTED, st.integers(0, 40)),
    st.builds(lambda line: (line + "\n", False), PRINTED),
    st.text(max_size=40).map(lambda text: (text, None)),
    (st.none() | st.integers()).map(lambda value: (value, False)),
)
REPAIR = status_inputs.lines("pve")["repair"].replace(str(printer.PLACEHOLDER), "beta")


@given(drawn=COMMANDS, name=NAMED, host=HOSTS)
@example(drawn=(REPAIR, True), name="beta", host="pve")
@example(drawn=("aw login beta --host pve --only claude", True), name="beta", host="pve")
@example(drawn=("aw deploy app", True), name="beta", host="pve")
@example(drawn=("aw code beta --host pve", True), name="beta", host="pve")
@example(drawn=("aw deploy beta; rm -rf ~", False), name="beta", host="")
@example(drawn=("aw deploy 'beta' $(id)", False), name="beta", host="pve")
@example(drawn=("rm -rf ~", False), name="beta", host="pve")
@example(drawn=("aw", False), name="beta", host="pve")
@example(drawn=("aw deploy 'unclosed", False), name="beta", host="pve")
@example(drawn=("restart it from Proxmox, then aw deploy beta", False), name="beta", host="pve")
@example(drawn=(EVIL, False), name="beta", host="pve")
@example(drawn=(7, False), name="beta", host="pve")
@example(drawn=(None, False), name="beta", host="")
def test_a_command_is_offered_with_copy_only_where_the_one_check_reads_it_as_an_aw_line(
    drawn: tuple[object, bool | None], name: str, host: str
) -> None:
    """P10: held(command) is command where it is a line the printer writes, each line a VM's report says to run among
    them, and never command where a shell's word, a quote or another program is added to one; any line it holds is
    one line a POSIX shell reads as aw and the words the one check reads."""
    command, offered = drawn
    assert all(screens.held(line) == line for line in status_inputs._commands(name, host).values())
    held = screens.held(command)
    if offered is not None:
        assert (held == command) is offered, (command, held)
    if held:
        assert isinstance(command, str) and held == one_line(command, screens.LINE_MOST)
        words = shlex.split(held)
        assert words[0] == "aw" and shlex.join(words) == held
        parse.read(words[1:])


@pytest.mark.anyio
async def test_an_age_is_old_once_the_next_read_is_past_due_and_a_time_to_come_is_said(tmp_path: Path) -> None:
    assert screens.OLD > status_read.PERIOD + status_read.DEADLINE
    back = (0, status_read.PERIOD + 1, screens.OLD, screens.OLD + 1, -screens.SKEW, -screens.SKEW - 1)
    drawn = []
    async with _screens(tmp_path) as shown:
        for read_at in (*(NOW - each for each in back), None, 1e300):
            fleet = _fleet()
            fleet["hosts"]["pve"]["read_at"] = read_at
            shown.answers.append(fleet)
            drawn.append(_marked((await shown.page("/")).text).hosts["pve"])
    assert [(host["age"], host["old"]) for host in drawn[:-1]] == [
        ("Read just now", False),
        ("Read 15 m ago", False),
        ("Read 26 m ago", False),
        ("Read 26 m ago", True),
        ("Read just now", False),
        ("Read at a time to come, by this controller's clock", True),
        (screens.UNSAID, True),
    ]
    assert "clock" not in drawn[-2] and "clock" not in drawn[-1], drawn
