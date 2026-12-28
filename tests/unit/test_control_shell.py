"""The page's shell, lib/claude_vm/control/service/page/shell.py and templates/shell.html
(docs/architecture/engine/11-control.md §16.11).

Every screen is drawn in the shell, which `page.render` builds once per request: a skip link to the main region, one
navigation named Main (the sidebar, and the rail at 768-1023 px) with the screen's own item, the longest of its links
that holds the page's path, marked current, one named Tabs (the phone's), and the main region; a bare page, a template
that extends `base.html` itself, has none of them and is drawn with no Shell built. The screens are read from the
application's own GET routes, through the service's parts as the browser job serves them, each route reached by a link a
page drew where it takes a value.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import time
import urllib.parse
from collections.abc import MutableMapping
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx2
import jinja2
import pytest
from starlette.applications import Starlette
from starlette.routing import Match, Route
from test_control_approvals import Unit
from test_control_screens import Standing, _document, _fleet

from claude_vm.control import names
from claude_vm.control.job import status_read
from claude_vm.control.service import admission, audit, health, holder, main, store
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import runs, session
from claude_vm.control.service.page.shell import Shell

NAME = "control.stand-in.ts.net"
PHONE = "100.64.0.7"
READ_JOB, RUN_JOB = "3f9a0c1e7b2d4a58", "5c6d7e8f9a0b1c2d"
SHELL = "shell.html"


def _put(connection: sqlite3.Connection) -> None:
    """phone1, a computer on its node with an SSH key; a status read of the fleet's two hosts; a run of phone1's."""
    connection.execute(
        "INSERT INTO devices (name, kind, node, public_key, fingerprint, added_at)"
        " VALUES ('phone1', 'computer', 'nPHONE1', 'ssh-ed25519 AAAA', 'SHA256:phone1', 0)"
    )
    now, given = int(time.time()), json.dumps(status_read.arguments(dict.fromkeys(("nuc", "pve"), {})))
    connection.execute(
        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at)"
        " VALUES (?, ?, 'succeeded', ?, ?, ?, ?)",
        (READ_JOB, names.READ_STATUS, READ_JOB, given, now - 150, now - 120),
    )
    connection.execute(
        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, device)"
        " VALUES (?, 'deploy', 'running', ?, '{\"names\": [\"delta\"]}', ?, 1)",
        (RUN_JOB, f"r-{RUN_JOB}", now - 30),
    )


class _Landmarks(HTMLParser):
    """A page's navigations by name, its main regions by id, its links to #main, the links of its Main navigation,
    and each item marked current with the navigation it is in."""

    def __init__(self) -> None:
        super().__init__()
        self.navs: list[str] = []
        self.mains: list[str | None] = []
        self.skips = 0
        self.current: list[tuple[str, str | None]] = []
        self.items: list[str] = []
        self.within: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        if tag == "nav":
            self.navs.append(str(given.get("aria-label")))
            self.within.append(self.navs[-1])
        if tag == "main":
            self.mains.append(given.get("id"))
        if tag == "a" and given.get("href") == "#main":
            self.skips += 1
        if tag == "a" and self.within[-1:] == ["Main"]:
            self.items.append(str(given.get("href")))
        if given.get("aria-current") == "page":
            self.current.append((self.within[-1] if self.within else "", given.get("href")))

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav" and self.within:
            self.within.pop()


def _landmarks(body: str) -> _Landmarks:
    found = _Landmarks()
    found.feed(body)
    found.close()
    return found


class _Hrefs(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        href = dict(attrs).get("href")
        if tag == "a" and href is not None:
            self.hrefs.append(href)


@dataclasses.dataclass
class Drawn:
    """A page answered: its path, its body, and the template and context the application drew it from."""

    path: str
    body: str
    template: str
    context: dict[str, Any]


async def _pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Drawn]:
    """Every page the application's GET routes answer phone1's session with: each route with no value once, and each
    that takes one at the first link a page drew to it, and an approval no page links."""

    async def sealed(self: holder.Holder) -> bool:
        return False

    async def held(self: holder.Holder) -> holder.Names | None:
        return holder.Names(frozenset())

    async def unreported() -> None:
        return None

    async def whois(address: str) -> str | None:
        return {PHONE: "nPHONE1"}.get(address)

    monkeypatch.setattr(admission, "accounts", lambda: {})
    monkeypatch.setattr(holder.Holder, "sealed", sealed)
    monkeypatch.setattr(holder.Holder, "held", held)
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    for host, read in _fleet()["hosts"].items():
        _document(jobs, READ_JOB, host, {**read["report"], "now": int(time.time()) - 120})
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_put)
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"))
        made = main.parts(opened, trail, NAME, "3.1.0", Standing(), lambda grants: Unit(), folder=jobs)
        made.health.report = health.Cached(unreported, health.REPORT_FOR, time.monotonic)
        app: Any = page_app.application(dataclasses.replace(made.page, whois=whois))
        drawn: dict[str, tuple[str, dict[str, Any]]] = {}

        async def debugged(scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
            path = scope.get("path", "")
            scope["extensions"] = {**scope.get("extensions", {}), "http.response.debug": {}}

            async def sent(message: MutableMapping[str, Any]) -> None:
                if message["type"] == "http.response.debug":
                    drawn[path] = (message["info"]["template"].name, dict(message["info"]["context"]))
                else:
                    await send(message)

            await app(scope, receive, sent)

        router = app
        while not isinstance(router, Starlette):
            router = router.app
        gets = [route for route in router.routes if isinstance(route, Route) and "GET" in (route.methods or ())]
        token = await session.opened(opened, "phone1", "nPHONE1")
        headers = {"x-forwarded-for": PHONE, "x-forwarded-host": NAME, "cookie": f"{session.COOKIE}={token}"}
        pages: list[Drawn] = []
        transport = httpx2.ASGITransport(app=debugged)
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost", headers=headers) as client:
            unvisited = list(gets)
            # An approval no page links: an unknown one draws approve.html, bare, with its 404.
            waiting = [route.path for route in gets if not route.param_convertors] + [runs.approval_path("0" * 32)]
            tried: set[str] = set()
            while waiting:
                href = waiting.pop(0)
                path = urllib.parse.urlsplit(href).path
                scope = {"type": "http", "path": path, "root_path": "", "method": "GET"}
                route = next((one for one in unvisited if one.matches(scope)[0] is Match.FULL), None)
                if route is None or href in tried:
                    continue
                tried.add(href)
                answer = await client.get(href)
                if not answer.headers.get("content-type", "").startswith("text/html") or path not in drawn:
                    continue
                unvisited.remove(route)
                pages.append(Drawn(href, answer.text, *drawn.pop(path)))
                links = _Hrefs()
                links.feed(answer.text)
                waiting += [one for one in links.hrefs if one.startswith("/") and not one.startswith("//")]
        await made.jobs.aclose()
        await trail.aclose()
    return pages


def _extended() -> dict[str, str | None]:
    """Each template the one environment loads, and the template it extends, read from its own source."""
    env = page_app.environment()
    assert env.loader is not None
    parents: dict[str, str | None] = {}
    for name in env.list_templates():
        found = env.parse(env.loader.get_source(env, name)[0]).find(jinja2.nodes.Extends)
        template = None if found is None else found.template
        parents[name] = template.value if isinstance(template, jinja2.nodes.Const) else None
    return parents


@pytest.mark.anyio
async def test_every_screen_is_drawn_in_the_shell_under_its_own_item_and_a_bare_page_in_none_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parents = _extended()
    screens = {name for name, parent in parents.items() if parent == SHELL}
    bare = {name for name, parent in parents.items() if parent == "base.html"} - {SHELL}
    pages = await _pages(tmp_path, monkeypatch)
    assert screens | bare <= {page.template for page in pages}
    for page in pages:
        marks = _landmarks(page.body)
        if page.template in screens:
            shell = page.context.get("shell")
            assert isinstance(shell, Shell) and shell.device == "phone1", page.path
            assert sorted(marks.navs) == ["Main", "More", "Tabs"], (page.path, marks.navs)
            assert (marks.mains, marks.skips) == (["main"], 1), page.path
            own = [href for nav, href in marks.current if nav == "Main"]
            assert len(own) == 1 and own[0] is not None, (page.path, marks.current)
            path = urllib.parse.urlsplit(page.path).path
            under = [href for href in marks.items if path == href or path.startswith(href.rstrip("/") + "/")]
            assert own[0] == max(under, key=len), (page.path, own)
        else:
            assert page.template in bare and "shell" not in page.context, page.path
            assert (marks.navs, marks.skips, marks.current, "main" in marks.mains) == ([], 0, [], False), page.path
