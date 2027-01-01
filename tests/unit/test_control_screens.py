"""The fleet's screens, lib/claude_vm/control/service/page/screens.py (docs/architecture/engine/11-control.md §16.11).

/ and /vm/<host>/<name> are drawn from what the status operation answers the session's caller, through the API's one
dispatch, and from the attention list's items that no document said. Each host's group and each machine say how long
ago their document was read and when, amber once the next read is past due, and a warm document is never called
current: a host the newest read did not read says so, with that read's own lines, a newer read that failed is said
beside the older documents, and no state is drawn without its age. Every value a machine or Proxmox supplied is one line
of plain text that the template engine escapes; a command is shown as said and offered with Copy only where it is an aw
line the one check reads and the printer writes the same, and the Claude app's link is a constant, never a URL a machine
printed. A running machine's CPU, memory and time up are drawn as at the read. A line the page can run is a form whose
fields read back to that line: a deploy posted to its operation's form, a sign-in to the machine's own path, which
answers its run or the machine's page with the refusal; Refresh asks a status read now. ?host= holds the fleet to one
of its hosts. The status operation is a stand-in answering in its shape (L21b's `status_read.shown`), and the deploy,
sign-in and read-now operations stand-ins in theirs, driven in the test's own process.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import re
import shlex
import time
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
from claude_vm.control.keys.store import GITHUB_LOGIN
from claude_vm.control.service import admission, api, approvals, attention, holder, listing, main, settings, store
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import ceremony, fleetwide, operations, screens, session
from claude_vm.control.service.page import runs as page_runs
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
NO_SETTINGS: Mapping[str, object] = {}
UNGIVEN = {"installed": True, "readable": True, "signed_in": False, "managed": True, "not_given": True}
TAILNET = {"enabled": True, "case": "Running"}
STOPPED_RC = {"installed": True, "login_stored": True, "remote_control_wanted": True, "service": WAITS}
LOGIN = status_inputs._commands("beta", "pve")["claude_login"]
START = printer.line("deploy", {"names": ["app"]}, refused=False, host_flag="pve")
UNREAD = "not read: it took longer than 120 s"
UNPINNED = "not read: the read job's key on alpha pins another release's probe"
MEND = printer.line("deploy", {"names": ["alpha"], "only": "configure"}, refused=False, host_flag="pve")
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
        **({"cpu": 0.25, "mem": 2 * GIB, "uptime": 3 * 3600} if state == "running" else {}),
        "needs_ssh": state == "running",
        "ssh": ssh,
        "created": NOW - 3 * 86400,
        "own_repos": None,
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
    beta["own_repos"] = ["api", "shared-lib"]
    beta["ssh"]["github"] = UNGIVEN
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


POSTED = {
    "origin": f"https://{NAME}",
    "sec-fetch-site": "same-origin",
    "content-type": "application/x-www-form-urlencoded",
}
CROSS_SITE = {**POSTED, "origin": "https://evil.example", "sec-fetch-site": "cross-site"}


@dataclass
class Screens:
    client: httpx2.AsyncClient
    answers: list[object]
    asked: list[api.Caller]
    listed: Listed
    cookie: dict[str, str]
    routes: list[BaseRoute]
    called: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    replies: dict[str, object] = field(default_factory=dict)
    served: api.Api | None = None
    by: list[str] = field(default_factory=list)
    kept: list[holder.Names | None] = field(default_factory=lambda: [None])

    async def page(self, path: str, address: str = PHONE, cookie: bool = True) -> httpx2.Response:
        headers = {"x-forwarded-for": address, "x-forwarded-host": NAME}
        return await self.client.get(path, headers={**headers, **(self.cookie if cookie else {})})

    async def post(
        self, path: str, body: Mapping[str, str] | None = None, headers: Mapping[str, str] = POSTED
    ) -> httpx2.Response:
        headers = {"x-forwarded-for": PHONE, "x-forwarded-host": NAME, **headers, **self.cookie}
        sent = urllib.parse.urlencode(body) if body is not None else ""
        return await self.client.post(path, content=sent, headers=headers)


@contextlib.asynccontextmanager
async def _screens(
    tmp_path: Path, documents: Path | None = None, acting: bool = False, layer: Mapping[str, object] = NO_SETTINGS
) -> AsyncIterator[Screens]:
    """The screens over the status stand-in (documents' read where given); where acting, the deploy, sign-in,
    read-now and runs' list operations as stand-ins in their shapes, each call kept with its caller's device and each
    answered from replies by its method (the runs' list none at first), and the fleet's settings as layer has them."""
    answers: list[object] = [_fleet()]
    asked: list[api.Caller] = []
    called: list[tuple[str, dict[str, object]]] = []
    replies: dict[str, object] = {listing.LOGS: {"jobs": []}}
    by: list[str] = []
    kept: list[holder.Names | None] = [None]

    async def held() -> holder.Names | None:
        return kept[-1]

    def stand_in(method: str) -> api.Handler:
        async def answer(given: Mapping[str, object], caller: api.Caller) -> object:
            called.append((method, dict(given)))
            by.append(str(caller.device))
            said = replies[method]
            if isinstance(said, api.Refused):
                raise said
            return said

        return answer

    async def status(given: Mapping[str, object], caller: api.Caller) -> object:
        asked.append(caller)
        answer = answers[-1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def shown(given: Mapping[str, object], caller: api.Caller) -> object:
        return {"settings": layer}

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
        request = {"request_id": api.Own("value", approvals._ID.fullmatch, True), "validate_only": api.Own("flag")}
        machine = api.Own("value", lambda value: re.fullmatch(r"[a-z][a-z0-9.-]*", value), True)
        acts = (
            api.Operation("deploy", "deploy", stand_in("deploy"), own=request),
            api.Operation(
                names.START_SIGNIN,
                None,
                stand_in(names.START_SIGNIN),
                own={**request, "machine": machine, "host": api.Own("value")},
            ),
            api.Operation(
                names.START_TAILSCALE, None, stand_in(names.START_TAILSCALE), own={**request, "machine": machine}
            ),
            api.Operation(
                names.RENEW_GITHUB,
                None,
                stand_in(names.RENEW_GITHUB),
                own={**request, "signin": api.Own("flag"), "deliver": api.Own("flag"), "names": api.Own("value")},
            ),
            api.Operation(status_read.REFRESH, None, stand_in(status_read.REFRESH)),
            api.Operation(
                listing.LOGS,
                "logs",
                stand_in(listing.LOGS),
                own={listing.MACHINE: api.Own("value"), listing.HOST: api.Own("value")},
            ),
        )
        fleet_s = api.Operation(settings.SHOWN, "settings", shown)
        served = api.Api("3.1.0", (made, *((*acts, fleet_s) if acting else ())))
        admitted = admission.Admission(served, opened, {}, rewrite, clock=lambda: NOW)
        listed = Listed()
        none = cast(Any, None)
        page = page_app.Page(
            NAME, served, admitted, none, none, act, whois, attention=listed, hosts=Standing().hosts, held=held
        )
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
            cookie = {"cookie": f"{session.COOKIE}={token}"}
            yield Screens(client, answers, asked, listed, cookie, _routes(page), called, replies, served, by, kept)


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
    meter's value and name, each need's link and words, each disabled control's words, and each term with its
    description, every value one line."""

    def __init__(self) -> None:
        super().__init__()
        self.hosts: dict[str, dict[str, object]] = {}
        self.meters: list[tuple[str, str]] = []
        self.needs: list[tuple[str, str]] = []
        self.need: list[str] | None = None
        self.disabled: list[str] = []
        self.terms: list[tuple[str, str]] = []
        self.header: dict[str, object] | None = None
        self.field, self.closing, self.held, self.term = "", "", list[str](), ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        classes = str(given.get("class") or "").split()
        if tag == "meter":
            self.meters.append((str(given.get("value")), str(given.get("aria-label"))))
        if tag == "li" and "need" in classes:
            self.need = ["", ""]
        elif tag == "a" and self.need is not None and not self.need[0]:
            self.need[0] = str(given.get("href"))
        if tag == "header" and "gh" in classes:
            self.header = {}
            return
        field = ""
        if self.header is not None and tag in ("h2", "span", "time"):
            field = {"h2": "host", "time": "clock"}.get(tag, "age" if "age" in classes else "count")
            if field == "age":
                self.header["old"] = "old" in classes
        elif given.get("aria-disabled") == "true" or (tag == "button" and "disabled" in given):
            field = "disabled"
        elif tag in ("dt", "dd"):
            field = tag
        if field:
            self.field, self.closing, self.held = field, tag, []

    def handle_data(self, data: str) -> None:
        if self.field:
            self.held.append(data)
        if self.need is not None:
            self.need[1] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "li" and self.need is not None:
            self.needs.append((self.need[0], " ".join(self.need[1].split())))
            self.need = None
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


@dataclass
class _Road:
    """A form the page posts a line by: the popover it is in ("" for none), its path, its fields, its button's words,
    and the line shown beside it."""

    menu: str
    action: str
    fields: dict[str, str]
    words: str = ""
    line: str = ""
    where: str = ""


class _Roads(HTMLParser):
    """Each form of class road on a page, with the line of class aline after it and the first class of the list item
    it is in, and each popover's ID."""

    def __init__(self) -> None:
        super().__init__()
        self.roads: list[_Road] = []
        self.popovers: list[str] = []
        self.menu, self.into, self.depth, self.where = "", "", 0, ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {key: value or "" for key, value in attrs}
        classes = given.get("class", "").split()
        if "popover" in given:
            self.popovers.append(given.get("id", ""))
            self.menu, self.depth = given.get("id", ""), 0
        if tag == "div" and self.menu:
            self.depth += 1
        if tag == "li":
            self.where = classes[0] if classes else ""
        if tag == "form" and "road" in classes:
            self.roads.append(_Road(self.menu, given["action"], {}, where=self.where))
        elif tag == "input" and self.roads and not self.roads[-1].words:
            self.roads[-1].fields[given["name"]] = given.get("value", "")
        elif tag == "button" and self.roads and not self.roads[-1].words:
            self.into = "words"
        elif tag == "code" and "aline" in classes and self.roads and not self.roads[-1].line:
            self.into = "line"

    def handle_data(self, data: str) -> None:
        if self.into:
            road = self.roads[-1]
            setattr(road, self.into, (getattr(road, self.into) + data).strip())

    def handle_endtag(self, tag: str) -> None:
        if tag in ("button", "code"):
            self.into = ""
        if tag == "li":
            self.where = ""
        if tag == "div" and self.menu:
            self.depth -= 1
            self.menu = self.menu if self.depth else ""


def _roads(body: str) -> _Roads:
    roads = _Roads()
    roads.feed(body)
    roads.close()
    return roads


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
        assert "Read 2 h ago" in one and f"by status read job {OLDER}" in one and missed in one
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
        # A running machine's figures, each as at the read: never a stopped one's.
        meters = [(value, name) for value, name in _marked(answer.text).meters if name.endswith("at the read")]
        assert (
            meters == [("0.25", "CPU at the read"), ("0.25", "Memory at the read")] * 3
            and text.count("at the read") == 3
        )


ALPHA = status_inputs._commands("alpha", "pve")
UNHOSTED = status_inputs._commands("alpha", "")
REMOTE = printer.line("deploy", {"names": ["alpha"], "tags": "claude_code"}, refused=False, host_flag="pve")
# A machine's page's next steps, alpha's, and app's deploy its document already lists, each line and the road of its
# button: its words, the path it posts to and its fields but the request's; None where the line keeps Copy alone.
STEPS = [
    ("alpha", ALPHA["reconfigure"], ("Configure again", "deploy", {"only": "configure", "host": "pve"})),
    ("alpha", REMOTE, ("Restart Remote Control", "deploy", {"tags": "claude_code", "host": "pve"})),
    ("alpha", ALPHA["claude_login"], ("Sign in to Claude", "/vm/pve/alpha", {"signin": "claude"})),
    ("alpha", UNHOSTED["github_login"], ("Sign in to GitHub", "/vm/pve/alpha", {"signin": "github"})),
    ("alpha", UNHOSTED["tailscale_login"], ("Sign in to Tailscale", "/vm/pve/alpha", {"signin": "tailscale"})),
    # GitHub's line with --host, which the controller's login refuses it: no road.
    ("alpha", ALPHA["github_login"], None),
    ("app", START, ("Deploy", "deploy", {"host": "pve"})),
    # A line held whole that is no deploy or sign-in.
    ("alpha", REPAIR, None),
]
# About's repositories of each machine's page: its own list's names, or, where it has none (None), the fleet's
# setting, linked.
REPOS = [("/vm/pve/alpha", None), ("/vm/pve/beta", ["api", "shared-lib"])]
# When _vm's documents say each VM was made, as About's time gives it.
CREATED = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - 3 * 86400))


@pytest.mark.anyio
async def test_a_machine_s_page_holds_its_sign_ins_next_steps_code_line_and_a_constant_claude_app_link(
    tmp_path: Path,
) -> None:
    async with _screens(tmp_path, acting=True) as shown:
        alpha, whole = (await shown.page("/vm/pve/alpha")).text, (await shown.page("/")).text
        said, words = _read(alpha), _words(alpha)
        assert not _strays(alpha, shown.routes) and screens.REMOTE_CONTROL in said.hrefs
        assert "Claude signed in" in words and "GitHub octo" in words and "Tailscale running" in words
        assert "None listed." in words and 'data-s="bad"' not in alpha
        assert set(said.copies) == {"aw code alpha --host pve"}
        assert f'<time datetime="{CREATED}">' in alpha
        # The sign-ins' rows each post their provider's sign-in, the line beside it the menu's.
        rows = [road for road in _roads(alpha).roads if road.where == "signrow"]
        assert [(road.words, road.fields["signin"]) for road in rows] == [
            ("Sign in to Claude", "claude"),
            ("Sign in to GitHub", "github"),
            ("Sign in to Tailscale", "tailscale"),
        ]
        for path, own in REPOS:
            page = (await shown.page(path)).text
            listed = dict(_marked(page).terms)["Repositories"]
            linked = fleetwide.settings_path(screens.PROJECTS) in _read(page).hrefs
            assert linked is (own is None) and all(name in listed for name in own or ()), (path, listed)

        beta = (await shown.page("/vm/pve/beta")).text
        said, words = _read(beta), _words(beta)
        assert not _strays(beta, shown.routes) and screens.REMOTE_CONTROL not in said.hrefs and EVIL not in said.copies
        assert "Open in the Claude app" in _marked(beta).disabled
        assert "Remote Control: waits for the login" in words and "Claude not signed in" in words
        assert LOGIN.endswith("--host pve") and EVIL in words and f"open {EVIL} to finish" in words
        assert EVIL not in said.hrefs and "aw code beta --host pve" in said.copies
        # test: card L13, GitHub's login not given to an agent's VM: said so, its sign-in beside it
        assert "GitHub not given (an agent's VM)" in words and "GitHub : not given (an agent's VM)" in _words(whole)
        assert "github" in [road.fields["signin"] for road in _roads(beta).roads if road.where == "signrow"]

        web = (await shown.page("/vm/nuc/web")).text
        assert screens.REMOTE_CONTROL not in _read(web).hrefs and "Remote Control: stopped" in _words(web)
        assert "4 cores · 8.0 GiB memory · 64 GiB disk" in _words(web)
        app = (await shown.page("/vm/pve/app")).text
        assert "Claude not read: it is stopped" in _words(app) and 'data-s="bad"' not in app
        assert 'data-s="off"' in app and screens.REMOTE_CONTROL not in _read(app).hrefs
        assert not [road for road in _roads(app).roads if road.where == "signrow"]

        fleet = _fleet()
        report = fleet["hosts"]["pve"]["report"]
        report["attention"] = [
            *report["attention"],
            *(_item("todo", name, f"step {at}", line) for at, (name, line, _) in enumerate(STEPS) if name == "alpha"),
        ]
        shown.answers.append(fleet)
        for name, line, road in STEPS:
            page = (await shown.page(screens.path("pve", name))).text
            mine = [one for one in _roads(page).roads if one.where == "nstep" and one.line == line]
            if road is None:
                assert not mine and line in _read(page).copies, line
                continue
            words, action, values = road
            assert len(mine) == 1, (line, mine)
            assert mine[0].words == words and re.fullmatch(r"[0-9a-f]{32}", mine[0].fields.pop("request_id"))
            if action == "deploy":
                given = operations.arguments(operations.schema("deploy"), mine[0].fields)
                wanted = {"names": [name], **{key: True if value == "on" else value for key, value in values.items()}}
                assert mine[0].action == operations.path("deploy") and given == wanted, (line, mine[0])
            else:
                assert (mine[0].action, mine[0].fields) == (action, values), (line, mine[0])

        fleet = _fleet()
        del fleet["hosts"]["nuc"]
        fleet["hosts"]["pve"]["report"]["attention"] += [
            _item("unread", "alpha", UNREAD),
            _item("unread", "alpha", UNPINNED, MEND),
        ]
        shown.answers.append(fleet)
        listed = attention.documented({"pve": fleet["hosts"]["pve"]["report"]})
        # app's step a person dismissed: the Inbox counts it no more.
        shown.listed.said = [
            dataclasses.replace(one, dismissed_at=NOW) if one.machine == "app" else one for one in listed
        ]
        whole = (await shown.page("/")).text
        said = _read(whole)
        # The fleet's second host, not read here, still has every line name its host.
        assert not _strays(whole, shown.routes) and "aw code alpha --host pve" in said.copies
        assert START in [road.line for road in _roads(whole).roads]
        assert "storage1 is 91% full" in _words(whole) and "did not read" not in _words(whole)
        # What the Inbox counts alone, what is wrong before the steps: alpha's line that carries no command is said over
        # its host's table instead, and the one that carries one is not.
        need = [
            (screens.path("pve", name), f"{name} on pve: {said}")
            for name, said in (
                ("alpha", UNPINNED),
                ("beta", "Claude is not signed in, so Remote Control is off"),
                ("beta", f"open {EVIL} to finish"),
            )
        ]
        drawn = _marked(whole).needs
        assert [href for href, _ in drawn] == [href for href, _ in need], drawn
        assert all(said in words for (_, said), (_, words) in zip(need, drawn, strict=True)), drawn
        assert f"alpha: {UNREAD}" in _words(whole) and f"alpha: {UNPINNED}" not in _words(whole)
        assert MEND in [road.line for road in _roads(whole).roads]


# A machine's runs as logs answers them, newest first: one past the five drawn, one with no screen (an ID of no job's
# form), each a verb's.
LOGGED = [
    {"id": f"{at:016x}", "kind": "deploy", "state": "succeeded", "started": NOW - 60 * at, "device": "phone1"}
    | {"command": "aw deploy alpha --host pve", "host": "pve", "machines": ["alpha"]}
    for at in range(1, 6)
]
LOGGED = [{**LOGGED[0], "id": "not a job"}, *LOGGED[1:], {**LOGGED[0], "id": "f" * 16}]


@pytest.mark.anyio
async def test_a_machine_s_recent_runs_are_logs_filtered_by_its_name_and_host_as_the_caller_each_linked_to_its_run(
    tmp_path: Path,
) -> None:
    async with _screens(tmp_path, acting=True) as shown:
        shown.replies[listing.LOGS] = {"jobs": LOGGED}
        page = (await shown.page("/vm/pve/alpha")).text
        each = zip(shown.called, shown.by, strict=True)
        logged = [(given, device) for (method, given), device in each if method == listing.LOGS]
        assert logged == [({listing.MACHINE: "alpha", listing.HOST: "pve"}, "phone1")]
        runs = [href for href in _read(page).hrefs if href.startswith("/runs/")]
        assert sorted(runs) == sorted(page_runs.path(one["id"]) for one in LOGGED[1:5]), runs
        assert not _strays(page, shown.routes)
        shown.replies[listing.LOGS] = api.Refused("internal")
        assert shown.served is not None
        refused = _words((await shown.page("/vm/pve/alpha")).text)
        assert str(shown.served.error("internal")["message"]) in refused
    (tmp_path / "unlisted").mkdir()
    async with _screens(tmp_path / "unlisted") as shown:
        page = (await shown.page("/vm/pve/alpha")).text
        assert "#runs" not in _read(page).hrefs and "runs" not in _read(page).ids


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
        shown.listed.said = attention.documented({"pve": _report([], items)})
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


def _items(name: str, host: str, twin: bool = False) -> list[tuple[str, str, dict[str, object]]]:
    """Each item of name's menu on host, by its words: the method it asks and the values its line reads back to,
    GitHub's and Tailscale's sign-ins with no --host, which the controller's login refuses them, and none of theirs
    where two hosts hold the name (twin); a stopped VM's, its start alone."""
    if name == "app":
        return [("Start", "deploy", {"start": True, "host": host})]
    unhosted = [
        ("Sign in to GitHub", names.RENEW_GITHUB, {"only": "github"}),
        ("Sign in to Tailscale", names.START_TAILSCALE, {"only": "tailscale"}),
    ]
    return [
        ("Sign in to Claude", names.START_SIGNIN, {"only": "claude", "host": host}),
        *([] if twin else unhosted),
        ("Configure again", "deploy", {"only": "configure", "host": host}),
        ("Restart Remote Control", "deploy", {"tags": "claude_code", "host": host}),
        ("Dry run", "deploy", {"check": True, "host": host}),
    ]


def _twinned() -> dict[str, Any]:
    fleet = _fleet()
    fleet["hosts"]["nuc"]["report"]["vms"] = [_vm("alpha", 201)]
    return fleet


def _one_read() -> dict[str, Any]:
    fleet = _fleet()
    del fleet["hosts"]["nuc"]
    return fleet


# A VM whose name holds to no pattern, its step a deploy of another name's: drawn with Copy alone, never a form.
UNLINKED = "gamma <b>"
CONFIGURE = printer.line("deploy", {"names": ["gamma"], "only": "configure"}, refused=False, host_flag="pve")
# The fleet's documents, each VM's host and name, and whether two hosts hold the name; what the key holder keeps.
MENUS = [
    (_fleet, [("pve", "alpha", False), ("pve", "beta", False), ("pve", "app", False)], None),
    # The fleet's second host not yet read: every line names its host all the same.
    (_one_read, [("pve", "alpha", False), ("pve", "app", False)], None),
    # A name two hosts hold: GitHub's and Tailscale's lines could name neither VM.
    (_twinned, [("pve", "alpha", True), ("nuc", "alpha", True)], None),
    # The key holder keeps no GitHub login, which a VM's menu does not make: GitHub's item leads to Credentials.
    (_fleet, [("pve", "alpha", False), ("pve", "beta", False)], holder.Names(frozenset({"claude_token"}))),
    # Live check F1: the login kept is one GitHub refused, which a delivery cannot hand on: it leads there alike.
    (_fleet, [("pve", "alpha", False)], holder.Names(frozenset({GITHUB_LOGIN}), frozenset({GITHUB_LOGIN}))),
]


@pytest.mark.anyio
@pytest.mark.parametrize("app", [False, True], ids=["the login's", "the App's"])
async def test_each_menu_item_posts_the_fields_its_line_reads_back_to_and_a_start_waits_for_its_approval(
    tmp_path: Path, app: bool
) -> None:
    """Each item, and under the GitHub App's opt-in, which hands the controller's login to no machine, GitHub's sign-in
    on a VM an agent made alone, whatever login is kept: a person's sign-in of it starts its mints (card L13)."""
    async with _screens(tmp_path, acting=True, layer={"github_app": app}) as shown:
        for documents, machines, kept in MENUS:
            shown.kept.append(kept)
            first = not app and kept is not None and (GITHUB_LOGIN not in kept.kept or GITHUB_LOGIN in kept.refused)
            answer = documents()
            report = answer["hosts"]["pve"]["report"]
            report["vms"] = [*report["vms"], _vm(UNLINKED, 109)]
            report["attention"] = [*report["attention"], _item("todo", UNLINKED, "configure it", CONFIGURE)]
            shown.answers.append(answer)
            page = (await shown.page("/")).text
            found = _roads(page)
            menus = [one for one in found.popovers if one not in ("more", "scope")]
            assert menus and all(re.fullmatch(r"[0-9]+-[0-9]+", one) for one in menus), found.popovers
            assert CONFIGURE in _read(page).copies and not [
                road for road in found.roads if "gamma" in road.fields.get("names", "")
            ]
            for host, name, twin in machines:
                path = screens.path(host, name)
                mine = [
                    road
                    for road in found.roads
                    if road.menu
                    and (path == road.action or (road.fields.get("names") == name and road.fields.get("host") == host))
                ]
                unhanded = first or (app and name != "beta")
                items = [item for item in _items(name, host, twin) if not (unhanded and item[1] == names.RENEW_GITHUB)]
                assert [road.words for road in mine] == [words for words, _, _ in items], (documents, host, name)
                led = 'href="/credentials#github_login">Sign in to GitHub at Credentials</a>'
                assert (led in page) is first and f"aw login {name} --only github" not in _read(page).copies
                for road, (_, method, values) in zip(mine, items, strict=True):
                    verb = "deploy" if method == "deploy" else "login"
                    assert operations.whole(verb, {"names": [name], **values}, road.line), (road, values)
                    assert re.fullmatch(r"[0-9a-f]{32}", road.fields.pop("request_id"))
                    if method != "deploy":
                        assert road.action == path and road.fields == {"signin": values["only"]}
                        continue
                    given = operations.arguments(operations.schema("deploy"), road.fields)
                    assert road.action == operations.path("deploy") and given == {"names": [name], **values}, road
                    start = "start" in road.fields
                    shown.replies["deploy"] = (
                        api.Refused(approvals.REQUIRED, approval="0" * 32, link="l", operation="o", digest="d")
                        if start
                        else {"id": JOB}
                    )
                    answered = await shown.post(road.action, {**road.fields, "request_id": "1" * 32})
                    assert answered.status_code == (202 if start else 303), road
                    assert shown.called[-1] == ("deploy", {**given, "request_id": "1" * 32})


@pytest.mark.anyio
async def test_a_sign_in_posted_to_a_machine_s_path_asks_its_method_and_goes_to_the_run_or_says_the_refusal(
    tmp_path: Path,
) -> None:
    rid = "2" * 32
    asked = {
        "claude": (names.START_SIGNIN, {"machine": "alpha", "host": "pve", "request_id": rid}),
        "tailscale": (names.START_TAILSCALE, {"machine": "alpha", "request_id": rid}),
        "github": (names.RENEW_GITHUB, {"deliver": True, "names": "alpha", "request_id": rid}),
    }
    async with _screens(tmp_path, acting=True) as shown:
        for provider, (method, wanted) in asked.items():
            shown.replies[method] = {"attempt": "a" * 32, "job_id": JOB, "state": "starting"}
            answer = await shown.post("/vm/pve/alpha", {"signin": provider, "request_id": rid})
            assert (answer.status_code, answer.headers["location"]) == (303, f"/runs/{JOB}"), provider
            assert shown.called[-1] == (method, wanted)
        shown.replies[names.START_SIGNIN] = api.Refused("internal")
        refused = await shown.post("/vm/pve/alpha", {"signin": "claude", "request_id": rid})
        assert shown.served is not None
        message = str(shown.served.error("internal")["message"])
        assert refused.status_code == 422 and message in _words(refused.text) and "alpha" in _words(refused.text)
        held = len(shown.called)
        for body in (
            {"signin": "claude"},
            {"signin": "gitlab", "request_id": rid},
            {"signin": "claude", "request_id": "x"},
        ):
            assert (await shown.post("/vm/pve/alpha", body)).status_code == 400, body
        assert (await shown.post("/vm/pve/-alpha", {"signin": "claude", "request_id": rid})).status_code == 404
        crossed = await shown.post("/vm/pve/alpha", {"signin": "claude", "request_id": rid}, CROSS_SITE)
        assert crossed.status_code == 403 and (await shown.post("/refresh", None, CROSS_SITE)).status_code == 403
        assert len(shown.called) == held

        for said, went in (({"state": "running", "job_id": JOB}, f"/runs/{JOB}"), ({"state": "due"}, "/")):
            shown.replies[status_read.REFRESH] = said
            answer = await shown.post("/refresh")
            assert (answer.status_code, answer.headers["location"]) == (303, went)
        assert shown.called[-1] == (status_read.REFRESH, {})
        assert (await shown.post("/refresh", {"x": "1"})).status_code == 400


@pytest.mark.anyio
async def test_the_fleet_is_held_to_the_host_its_query_names_where_that_is_one_of_the_fleet_s(tmp_path: Path) -> None:
    async with _screens(tmp_path) as shown:
        scoped = {}
        for query in ("", "?host=pve", "?host=nuc", "?host=mars", "?host=PVE", "?host="):
            scoped[query] = sorted(_marked((await shown.page("/" + query)).text).hosts)
        # A host of the fleet's no read has landed for: none of the others' machines drawn under its name.
        shown.answers.append(_one_read())
        unread = (await shown.page("/?host=nuc")).text
    assert _marked(unread).hosts == {} and screens.HOST_UNREAD.format(host="nuc") in _words(unread)
    both = ["nuc", "pve"]
    assert scoped == {
        "": both,
        "?host=pve": ["pve"],
        "?host=nuc": ["nuc"],
        "?host=mars": both,
        "?host=PVE": both,
        "?host=": both,
    }
