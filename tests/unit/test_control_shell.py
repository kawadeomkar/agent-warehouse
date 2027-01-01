"""The page's shell, lib/claude_vm/control/service/page/shell.py and templates/shell.html
(docs/architecture/engine/11-control.md §16.11).

Every screen is drawn in the shell, which `page.render` builds once per request: a skip link to the main region, one
navigation named Main (the sidebar, and the rail at 768-1023 px) with the screen's own item, the longest of its links
that holds the page's path, marked current, one named Tabs (the phone's), and the main region; a bare page, a template
that extends `base.html` itself, has none of them and is drawn with no Shell built. The screens are read from the
application's own GET routes, through the service's parts as the browser job serves them, each route reached by a link a
page drew where it takes a value. The shell draws the view a device keeps in `__Host-aw-view`, read strictly and set
by `POST /view` alone; the session's time left by the page's clock; the jobs open, unread while a review is owed; and,
where the fleet has two hosts or more, the fleet's scope, every host and all of them, the one shown marked.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import sqlite3
import time
import urllib.parse
from collections.abc import AsyncIterator, MutableMapping
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx2
import jinja2
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from starlette.applications import Starlette
from starlette.routing import Match, Route
from test_control_approvals import Unit
from test_control_screens import Standing, _document, _fleet

from claude_vm.control import names, restore
from claude_vm.control.job import status_read
from claude_vm.control.service import admission, audit, health, holder, jobs, main, store
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import runs, session, shell
from claude_vm.control.service.page.shell import Shell

NAME = "control.stand-in.ts.net"
ORIGIN = f"https://{NAME}"
PHONE = "100.64.0.7"
READ_JOB, RUN_JOB = "3f9a0c1e7b2d4a58", "5c6d7e8f9a0b1c2d"
SHELL = "shell.html"
POSTING = {"origin": ORIGIN, "sec-fetch-site": "same-origin", "content-type": page_app.FORM}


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
    and each item marked current, as the page or as the section it is in, with the navigation it is in."""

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
        if given.get("aria-current") in ("page", "true"):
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


@dataclasses.dataclass
class World:
    """The service's parts over a scratch store with phone1's session: its client, store, session's token and expiry,
    the clock its page reads, which a test moves, the pages drawn, the routes, and the Page the application serves."""

    client: httpx2.AsyncClient
    store: store.Store
    token: str
    expires_at: int
    now: list[float]
    drawn: dict[str, tuple[str, dict[str, Any]]]
    routes: list[Route]
    page: page_app.Page

    def headers(self, cookie: str = "", **more: str) -> dict[str, str]:
        return {"cookie": f"{session.COOKIE}={self.token}{cookie}", **more}

    async def get(self, href: str, cookie: str = "") -> Drawn | None:
        """The page href answers with the session's cookie and cookie beside it, or None where it is no page drawn."""
        answer = await self.client.get(href, headers=self.headers(cookie))
        path = urllib.parse.urlsplit(href).path
        if not answer.headers.get("content-type", "").startswith("text/html") or path not in self.drawn:
            return None
        return Drawn(href, answer.text, *self.drawn.pop(path))

    async def audited(self) -> int:
        counted = await self.store.read(lambda connection: connection.execute("SELECT count(*) FROM audit").fetchone())
        return counted[0]


@contextlib.asynccontextmanager
async def _world(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fleet: dict[str, Any] | None = None,
    tally_wait: float = 0.5,
    hung: bool = False,
) -> AsyncIterator[World]:
    """The service's parts as the browser job serves them, over fleet's documents (_fleet's where None), the shell
    waiting tally_wait at most on the Inbox's count, a key holder that never says whether it is sealed where hung, each
    page's template and context kept as it is drawn."""
    never = asyncio.Event()

    async def sealed(self: holder.Holder) -> bool:
        if hung:
            await never.wait()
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
    folder = tmp_path / "jobs"
    folder.mkdir()
    for host, read in (fleet or _fleet())["hosts"].items():
        _document(folder, READ_JOB, host, {**read["report"], "now": int(time.time()) - 120})
    now = [time.time()]
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_put)
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"))
        made = main.parts(opened, trail, NAME, "3.1.0", Standing(), lambda grants: Unit(), folder=folder)
        made.health.report = health.Cached(unreported, health.REPORT_FOR, time.monotonic)
        served = dataclasses.replace(made.page, whois=whois, clock=lambda: now[0], tally_wait=tally_wait)
        app: Any = page_app.application(served)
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
        token = await session.opened(opened, "phone1", "nPHONE1")
        assert token is not None
        expires = await opened.read(lambda connection: connection.execute("SELECT expires_at FROM sessions").fetchone())
        headers = {"x-forwarded-for": PHONE, "x-forwarded-host": NAME}
        transport = httpx2.ASGITransport(app=debugged)
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost", headers=headers) as client:
            routes = [route for route in router.routes if isinstance(route, Route)]
            yield World(client, opened, token, expires[0], now, drawn, routes, made.page)
        await made.jobs.aclose()
        await trail.aclose()


async def _asked(world: World, confirm: str = "alpha") -> httpx2.Response:
    """The delete screen's form posted for alpha on pve, typed confirm: 303 to its approval where typed right."""
    body = urllib.parse.urlencode({"names": "alpha", "host": "pve", "confirm": confirm, "request_id": "page-1"})
    return await world.client.post("/delete", content=body.encode(), headers=world.headers(**POSTING))


async def _pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Drawn]:
    """Every page the application's GET routes answer phone1's session with: each route with no value once, and each
    that takes one at the first link a page drew to it, an approval no page links, and one whose asker is revoked
    between approval.get and the read of its kind (#439)."""

    async def revoked(self: admission.Admission, device: str) -> None:
        return None

    async with _world(tmp_path, monkeypatch) as world:
        gets = [route for route in world.routes if "GET" in (route.methods or ())]
        pages: list[Drawn] = []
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
            page = await world.get(href)
            if page is None:
                continue
            unvisited.remove(route)
            pages.append(page)
            links = _Hrefs()
            links.feed(page.body)
            waiting += [one for one in links.hrefs if one.startswith("/") and not one.startswith("//")]
        approval = (await _asked(world)).headers["location"]
        monkeypatch.setattr(admission.Admission, "kind", revoked)
        pages.append(await world.get(approval) or Drawn(approval, "", "", {}))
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
            assert len([nav for nav, _ in marks.current if nav == "Tabs"]) == 1, (page.path, marks.current)
        else:
            assert page.template in bare and "shell" not in page.context, page.path
            assert (marks.navs, marks.skips, marks.current, "main" in marks.mains) == ([], 0, [], False), page.path


class _Shelled(HTMLParser):
    """What of the view and the session a page marks: the root's theme, the body's commands and poll, the theme colours
    with their media, each badge shown's count, whether each time left is marked a warning, where its view's forms go
    back, and its main region's words."""

    def __init__(self) -> None:
        super().__init__()
        self.theme: str | None = None
        self.commands: str | None = None
        self.colours: list[tuple[str | None, str | None]] = []
        self.badges: list[str] = []
        self.warned: list[bool] = []
        self.counting = False
        self.back: str | None = None
        self.poll: str | None = None
        self.main: list[str] = []
        self.within = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        classes = str(given.get("class") or "").split()
        if tag == "html":
            self.theme = given.get("data-theme")
        if tag == "body":
            self.commands = given.get("data-cmd")
            self.poll = given.get("data-poll")
        if tag == "meta" and given.get("name") == "theme-color":
            self.colours.append((given.get("content"), given.get("media")))
        if tag == "main":
            self.within = True
        if "badge" in classes:
            self.counting = "hidden" not in given
        if "left" in classes:
            self.warned.append("warn" in classes)
        if tag == "input" and given.get("name") == "back":
            self.back = given.get("value")

    def handle_data(self, data: str) -> None:
        if self.counting:
            self.badges.append(data.strip())
            self.counting = False
        if self.within:
            self.main += data.split()

    def handle_endtag(self, tag: str) -> None:
        if tag == "main":
            self.within = False


def _shelled(body: str) -> _Shelled:
    found = _Shelled()
    found.feed(body)
    found.close()
    return found


ENVIRONMENT = page_app.environment()


def _drawn(seen: shell.View) -> str:
    """The shell drawn by the one environment for a view seen, with nothing else of a request in it."""
    made = Shell("runs", "phone1", seen.commands == "on", seen.theme, "/runs", 600, False, 0)
    return ENVIRONMENT.get_template(SHELL).render(title="Runs", ceremony="", theme=seen.theme, shell=made)


FORMED = {f"{commands}.{theme}": (commands, theme) for commands in shell.COMMANDS for theme in shell.THEMES}
NEAR = st.builds(
    "{}.{}".format,
    st.sampled_from([*shell.COMMANDS, "ON", "", "on "]),
    st.sampled_from([*shell.THEMES, "Dark", "", "dark.x"]),
)


@given(st.one_of(st.sampled_from(sorted(FORMED)), NEAR, st.text(max_size=40)))
@example("")
@example("on.dark.x")
@example("On.dark")
@example("on.dark;x")
@example("on.dark" * 64)
def test_the_view_cookie_reads_a_well_formed_value_as_itself_and_any_other_as_the_default_never_drawn(
    value: str,
) -> None:
    seen = shell.view(value)
    page = _drawn(seen)
    marks, plain = _shelled(page), _shelled(_drawn(shell.View()))
    if value not in FORMED:
        assert seen == shell.View() == shell.view(None) and page == _drawn(shell.View())
        return
    commands, theme = FORMED[value]
    assert seen.value == value and (seen.commands, seen.theme) == (commands, theme)
    assert (marks.theme, marks.commands) == (None if theme == "auto" else theme, commands)
    by_scheme = {str(media): colour for colour, media in plain.colours}
    forced = [(colour, None) for media, colour in by_scheme.items() if media.endswith(f" {theme})")]
    assert marks.colours == (plain.colours if theme == "auto" else forced) and len(plain.colours) == 2


@pytest.mark.anyio
async def test_a_view_posted_is_kept_by_its_cookie_alone_and_goes_back_to_a_page_the_page_routes_or_to_the_fleet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A good form, one switch's, sets the view's cookie, the other switch as the device's cookie holds it, and answers
    303 to its own page; a back of another origin, of no route of the page's or with a dot segment goes to /; a form
    of no session is 401, one of a value outside its set or of both switches 400. The page then draws the view kept,
    a bare page its theme but the worker's offline page, and a cookie of no view's, as its header carries it, is read
    as the default and drawn nowhere. A screen drawn as a POST's answer sends its view back to its own GET."""
    backs = {
        "/runs": "/runs",
        "/runs?show=failed": "/runs?show=failed",
        "/search?q=a:b": "/search?q=a:b",
        "https://evil.example/": "/",
        "//x": "/",
        "/nothing": "/",
        "/vm/pve/../../x": "/",
        "/\\evil.example": "/",
    }
    # The device's view before, the one switch posted, and the view kept: the other switch is never the form's.
    keeps = {
        ("on.auto", "theme", "dark"): "on.dark",
        ("on.dark", "cmd", "off"): "off.dark",
        ('"on.dark"', "cmd", "off"): "off.auto",
    }
    odd = ("on.zq-no-view-of-ours", '"on.dark"', '"on\\056dark"')
    async with _world(tmp_path, monkeypatch) as world:

        async def posted(cookie: bool = True, origin: str = ORIGIN, view: str = "on.auto", **given: str) -> Any:
            body = urllib.parse.urlencode(given or {"theme": "dark", "back": "/runs"}).encode()
            headers = world.headers(f"; {shell.VIEW}={view}", **{**POSTING, "origin": origin}) if cookie else POSTING
            return await world.client.post("/view", content=body, headers=headers)

        went = {back: await posted(theme="dark", back=back) for back in backs}
        kept_by = {key: await posted(view=key[0], **{key[1]: key[2], "back": "/runs"}) for key in keeps}
        refused = {
            "no session": (await posted(cookie=False)).status_code,
            "a post of another origin": (await posted(origin="https://evil.example")).status_code,
            "a theme of no set": (await posted(theme="blue", back="/runs")).status_code,
            "commands of no set": (await posted(cmd="yes", back="/runs")).status_code,
            "both switches": (await posted(cmd="on", theme="dark", back="/runs")).status_code,
        }
        kept = await world.get("/runs", f"; {shell.VIEW}=on.dark")
        unread = [await world.get("/runs", f"; {shell.VIEW}={value}") for value in odd]
        answered = await _asked(world, confirm="not-alpha")
        back = _shelled(answered.text).back
        again = await world.get(str(back))
        approval = (await _asked(world)).headers["location"]
        bare = [await world.get(path, f"; {shell.VIEW}=on.dark") for path in ("/signin", approval, "/offline")]
    assert {back: (one.status_code, one.headers["location"]) for back, one in went.items()} == {
        back: (303, to) for back, to in backs.items()
    }
    cookies = {one.headers["set-cookie"] for one in went.values()}
    assert len(cookies) == 1
    name, _, rest = cookies.pop().partition("=")
    value, *attributes = (part.strip() for part in rest.split(";"))
    assert (name, value) == (shell.VIEW, "on.dark")
    assert sorted(attributes) == sorted(["Secure", "HttpOnly", "SameSite=Strict", "Path=/", f"Max-Age={365 * 86400}"])
    assert {key: one.headers["set-cookie"].split(";")[0] for key, one in kept_by.items()} == {
        key: f"{shell.VIEW}={to}" for key, to in keeps.items()
    }
    assert refused == {
        "no session": 401,
        "a post of another origin": 403,
        "a theme of no set": 400,
        "commands of no set": 400,
        "both switches": 400,
    }
    assert kept is not None and None not in unread
    assert (kept.context["shell"].commands, kept.context["shell"].theme) == (True, "dark")
    assert (_shelled(kept.body).theme, _shelled(kept.body).commands) == ("dark", "on")
    for one, value in zip(unread, odd, strict=True):
        assert one is not None and (_shelled(one.body).theme, _shelled(one.body).commands) == (None, "off"), value
        assert value not in one.body
    assert answered.status_code == 422 and again is not None and again.template == "delete.html", back
    assert [None if one is None else (one.template, _shelled(one.body).theme) for one in bare] == [
        ("signin.html", "dark"),
        ("approve.html", "dark"),
        ("offline.html", None),
    ]


@pytest.mark.anyio
async def test_the_badges_count_the_open_jobs_and_what_waits_and_a_review_owed_reads_none_and_writes_no_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """job.list read as the caller where it may: its count on Runs, the same while the schedule's own jobs run;
    inbox.read's counts.total but its setup tasks on Inbox, over the fleet and in the Inbox's own line, the number the
    poll's own read gives, polled at the page's interval; a rebuild's review owed, which both are outside: no read,
    badge, poll or audit row; a key holder that does not answer: the page drawn past the shell's wait with the Inbox's
    badge hidden, its poll kept (§16.11)."""
    async with _world(tmp_path, monkeypatch) as world:
        states = f"({', '.join('?' * len(jobs.OPEN))})"
        query = f"SELECT count(*) FROM jobs WHERE state IN {states}"
        running = (await world.store.read(lambda connection: connection.execute(query, jobs.OPEN).fetchone()))[0]
        calling = {**POSTING, "content-type": page_app.JSON}
        polled = await world.client.post("/call/inbox.read", content=b"{}", headers=world.headers(**calling))
        counts = polled.json()["result"]["counts"]
        waits = counts["total"] - counts["setup"]
        await world.store.write(
            lambda connection: connection.executemany(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at)"
                " VALUES (?, ?, 'running', ?1, '{}', 0)",
                [(f"{at:016x}", kind) for at, kind in enumerate((names.READ_STATUS, names.RENEW_GITHUB))],
            )
        )
        shown = await world.get("/control")
        counting = [" ".join(_shelled((await world.get(path)).body).main) for path in ("/", "/inbox")]
        before = await world.audited()
        await world.store.write(
            lambda connection: connection.execute(
                "INSERT INTO settings (name, value, changed_at) VALUES (?, 'phone1', 0)", (restore.REVIEW,)
            )
        )
        reviewing = await world.get("/control")
        after = await world.audited()
    unanswered = tmp_path / "hung"
    unanswered.mkdir()
    async with _world(unanswered, monkeypatch, tally_wait=0.01, hung=True) as world:
        stalled = await asyncio.wait_for(world.get("/runs"), 5)
    assert stalled is not None and stalled.context["shell"].inbox == 0
    assert (_shelled(stalled.body).badges, _shelled(stalled.body).poll) == ([str(running)] * 2, str(world.page.poll))
    assert shown is not None and reviewing is not None and running > 0 and waits > 0 and counts["setup"] > 0
    assert (shown.context["shell"].running, shown.context["shell"].inbox) == (running, waits)
    assert all(shell.needing(waits, False) in words for words in counting), (waits, counting)
    assert _shelled(shown.body).badges == [str(waits), str(running)] * 2
    assert _shelled(shown.body).poll == str(world.page.poll)
    assert (reviewing.context["shell"].running, reviewing.context["shell"].inbox) == (None, 0)
    assert (_shelled(reviewing.body).badges, _shelled(reviewing.body).poll) == ([], None)
    assert after == before


@pytest.mark.anyio
async def test_the_footer_s_time_left_is_the_session_s_by_the_page_s_clock_and_warns_under_its_mark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _world(tmp_path, monkeypatch) as world:
        left = []
        for at in (world.expires_at - session.LIFE, world.expires_at - shell.WARN, world.expires_at - shell.WARN + 1):
            world.now[0] = at
            drawn = await world.get("/operations")
            assert drawn is not None
            left.append((drawn.context["shell"].left, drawn.context["shell"].warn, _shelled(drawn.body).warned))
    whole, mark = session.LIFE // 60, shell.WARN // 60
    assert left == [(whole, False, [False] * 2), (mark, False, [False] * 2), (mark - 1, True, [True] * 2)]


class _Scoped(HTMLParser):
    """The scope's links on a page, each with whether it is marked the one shown."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, bool]] = []
        self.inside = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        if given.get("id") == "scope":
            self.inside = 1
        elif tag == "div" and self.inside:
            self.inside += 1
        if tag == "a" and self.inside:
            self.links.append((str(given.get("href")), given.get("aria-current") == "true"))

    def handle_endtag(self, tag: str) -> None:
        if tag == "div" and self.inside:
            self.inside -= 1


def _scoped(body: str) -> list[tuple[str, bool]]:
    scoped = _Scoped()
    scoped.feed(body)
    scoped.close()
    return scoped.links


@pytest.mark.anyio
async def test_the_fleet_s_scope_is_drawn_with_two_hosts_or_more_and_marks_the_one_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = [("nuc", "pve")]

    async def hosts(self: Standing) -> tuple[str, ...]:
        return held[0]

    monkeypatch.setattr(Standing, "hosts", hosts)
    async with _world(tmp_path, monkeypatch) as world:
        every, one, odd = [await world.get(href) for href in ("/", "/?host=pve", "/?host=mars")]
        held[0] = ("pve",)
        alone = await world.get("/")
    assert every is not None and one is not None and odd is not None and alone is not None
    links = ["/", "/?host=nuc", "/?host=pve"]
    assert _scoped(every.body) == [(href, href == "/") for href in links] == _scoped(odd.body)
    assert _scoped(one.body) == [(href, href == "/?host=pve") for href in links]
    assert one.context["shell"].scope == "pve" and [group.host for group in one.context["fleet"].groups] == ["pve"]
    assert _scoped(alone.body) == [] and alone.context["shell"].hosts == ()
