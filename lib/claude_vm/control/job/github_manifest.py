"""The kind names.MAKE_GITHUB_APP: the owner's GitHub App made by GitHub's manifest flow at the controller, a page on
its loopback that the owner's browser posts to GitHub, and GitHub's redirect back to it with a code, converted for the
App's ID and key, which go into the key holder alone, over a kept App's only where the run is asked to replace it;
then the App's install page is said (§16.11)."""

from __future__ import annotations

import hmac
import html
import json
import os
import secrets
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import github, github_app
from claude_vm.control.keys import store
from claude_vm.control.service import jobs
from claude_vm.control.service.api import Refused as Answered
from claude_vm.secret import Secret

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.job.main import Context
    from claude_vm.vendors.github import GitHub, Made

LOOPBACK: Final = "127.0.0.1"
PORT: Final = 18915
WAIT: Final = 900.0
READ: Final = 10.0
LINE_MOST: Final = 8192
HEADERS_MOST: Final = 64
NONCE_BYTES: Final = 24
LOCK: Final = "github-app"
BACK: Final = "/made"
EVENT: Final = "github.app"
GITHUB_API: Final = "api.github.com"
GITHUB_WEB: Final = "https://github.com"
ENTERPRISE_API: Final = "/api/v3"
HOOK: Final = "https://example.com/"
PERMISSIONS: Final = MappingProxyType({"contents": "write", "metadata": "read"})
PLAN: Final = jobs.Plan(lambda arguments: {LOCK: jobs.Mode.EXCLUSIVE}, lambda arguments: ["make", "keep"])
WAITING: Final = (
    "open {page} in a browser whose port {port} reaches the controller's loopback (an SSH forward to it) and make the"
    " App at GitHub's page it posts to: GitHub sends the browser back here"
)
REPLACE: Final = "replace"
KEPT: Final = (
    "a GitHub App is kept on the controller already, and no other is made unless asked: an App deleted at GitHub, or"
    f" whose key is lost, is replaced by this run asked to replace one ({names.MAKE_GITHUB_APP} with {REPLACE}), which"
    " puts the new App's ID and key over the kept ones"
)
OTHER: Final = "this redirect is not the one of the controller's page, its state another: nothing is made of it"
MORE: Final = "{more} more redirects of another state were refused, none of them said"
CODELESS: Final = "GitHub's redirect brought no code: nothing is made of it"
TAKEN: Final = "the App of this page is made already: nothing more is made of this redirect"
UNASKED: Final = "the controller's page answers its own address and GitHub's redirect alone"
UNREAD: Final = "the controller's page did not read that request"
BUSY: Final = "the controller's port {port} on its loopback is not free ({why}): no App is made"
UNUSABLE: Final = (
    "GitHub's API at {api} cannot be used from the controller ({why}): no page is served and no App is made"
)
REFUSED: Final = (
    "GitHub refused the code its redirect brought ({status}), so no key of the App is kept: delete the App GitHub made"
    " at {web}/settings/apps, then make it again"
)
UNCONVERTED: Final = (
    "GitHub's conversion of the code its redirect brought failed ({why}), so no key of the App is kept: delete the App"
    " GitHub made at {web}/settings/apps, then make it again"
)
UNKEPT: Final = (
    "the GitHub App {slug} is made, but its key was not kept on the controller: delete it at"
    " {web}/settings/apps/{slug}, then make it again{again}"
)
AGAIN: Final = f" with {REPLACE}"
UNKEPT_ID: Final = (
    "the GitHub App {slug} is made and its key put in the key holder, but its ID was not kept, so no mint finds it:"
    " delete it at {web}/settings/apps/{slug}, then make it again; the key left is never read without an ID, and the"
    " next make puts its own over it"
)
UNREPLACED_ID: Final = (
    "the GitHub App {slug} is made and its key put in the key holder over the kept App's, but its ID was not kept, so"
    " no mint works until both are the new App's: delete it at {web}/settings/apps/{slug}, then make it again with"
    f" {REPLACE}"
)
UNANSWERED: Final = (
    "GitHub's redirect did not come back within {minutes} minutes, so no App's key is kept: an App made at GitHub's"
    " page since is left at {web}/settings/apps, to delete there; make it again, the owner at GitHub's page"
)
MADE: Final = (
    "the GitHub App {slug} is made, its ID and key kept in the controller's key holder alone: install it at {install}"
    " on {where}, on the repositories the machines list"
)
ELSEWHERE: Final = (
    "; GitHub made it under {owner}, though github_username names {user}, and a private App is installed on its own"
    " account alone: set github_username to {owner}, or delete the App and make it again signed in as {user}"
)
CONVERT: Final = 8.0

Settings = Callable[["Context"], Awaitable[Mapping[str, object]]]
Client = Callable[[Mapping[str, object]], "GitHub"]


async def unsettled(ctx: Context) -> Mapping[str, object]:
    """No settings read: what the job's table is given until the fleet's settings reach a job (the wiring's)."""
    raise github.Failed("the fleet's settings do not reach a job yet, so no GitHub App is made")


def opened(settings: Mapping[str, object]) -> GitHub:
    """The GitHub App's API for settings, as a mint opens it (github_app.api)."""
    return github_app.api(settings, os.environ)


@dataclass(frozen=True)
class Answer:
    """What the page answers a request: its status, the page it shows, and where it sends the browser."""

    status: int
    body: str
    location: str | None = None

    def encoded(self, web: str) -> bytes:
        """The answer as HTTP/1.1 writes it, closing its connection, under a policy that loads nothing and posts a
        form to web's origin alone."""
        origin = urllib.parse.urlunsplit(urllib.parse.urlsplit(web)[:2] + ("", "", ""))
        body = self.body.encode()
        policy = f"default-src 'none'; form-action {origin}; frame-ancestors 'none'; base-uri 'none'"
        lines = [
            f"HTTP/1.1 {int(self.status)} {HTTPStatus(self.status).phrase}",
            "Content-Type: text/html; charset=utf-8",
            f"Content-Length: {len(body)}",
            f"Content-Security-Policy: {policy}",
            "X-Content-Type-Options: nosniff",
            "Referrer-Policy: no-referrer",
            "Cache-Control: no-store",
            "Connection: close",
        ]
        if self.location is not None:
            lines.append(f"Location: {self.location}")
        return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


class Flow:
    """One run's page and GitHub's redirect to it: the work, its job's context, the client of the App's API opened
    before the page is served, the settings, GitHub's web address, the state GitHub hands back, the page's own path,
    the redirects of another state refused, done, the App's install page once it is made and kept, and whether it
    replaces an App kept."""

    def __init__(
        self,
        make: Make,
        ctx: Context,
        hub: GitHub,
        settings: Mapping[str, object],
        web: str,
        done: asyncio.Future[str],
        replacing: bool = False,
    ) -> None:
        self.make, self.ctx, self.hub, self.settings, self.web, self.done = make, ctx, hub, settings, web, done
        self.replacing = replacing
        self.state = secrets.token_urlsafe(NONCE_BYTES)
        self.page = "/" + secrets.token_urlsafe(NONCE_BYTES)
        self.port = 0
        self.taken = False
        self.refused = 0

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection to the page: its request read within READ seconds, answered, and the connection closed."""
        import asyncio

        try:
            try:
                method, target = await asyncio.wait_for(request(reader), READ)
            except (TimeoutError, ValueError, ConnectionError, asyncio.IncompleteReadError):
                said = Answer(HTTPStatus.BAD_REQUEST, shown(UNREAD))
            else:
                said = await self.routed(method, target)
            writer.write(said.encoded(self.web))
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def routed(self, method: str, target: str) -> Answer:
        """The answer to method at target: the page at its own path; GitHub's redirect, its state this run's, converted
        and kept once, any failure of it a Failed naming the App to delete; any other refused, the first redirect of
        another state said in an event and the rest counted."""
        try:
            parts = urllib.parse.urlsplit(target)
        except ValueError:
            return Answer(HTTPStatus.BAD_REQUEST, shown(UNREAD))
        if method != "GET":
            return Answer(HTTPStatus.METHOD_NOT_ALLOWED, shown(UNASKED))
        if parts.path == self.page and not parts.query:
            return Answer(HTTPStatus.OK, self.form())
        if parts.path != BACK:
            return Answer(HTTPStatus.NOT_FOUND, shown(UNASKED))
        query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
        state, code = query.get("state", []), query.get("code", [])
        if len(state) != 1 or not hmac.compare_digest(state[0].encode(), self.state.encode()):
            self.refused += 1
            if self.refused == 1:
                self.ctx.emit(EVENT, github.CONTROLLER, OTHER, state="refused")
            return Answer(HTTPStatus.BAD_REQUEST, shown(OTHER))
        if len(code) != 1 or not code[0]:
            return Answer(HTTPStatus.BAD_REQUEST, shown(CODELESS))
        if self.taken:
            return Answer(HTTPStatus.CONFLICT, shown(TAKEN))
        self.taken = True
        try:
            said, install = await self.kept(code[0])
        except Exception as error:
            said = UNCONVERTED.format(why=type(error).__name__, web=self.web)
            failed = error if isinstance(error, github.Failed) else github.Failed(said)
            self.done.set_exception(failed)
            return Answer(HTTPStatus.BAD_GATEWAY, shown(str(failed)))
        self.done.set_result(install)
        return Answer(HTTPStatus.SEE_OTHER, shown(said), install)

    async def kept(self, given: str) -> tuple[str, str]:
        """The code converted at GitHub's API within CONVERT seconds and the App's key, then its ID, put in the key
        holder, inside a stop's grace; what is said of it, and the App's install page. Failed, naming what to delete at
        GitHub, where any of the three fails."""
        import asyncio

        code = self.ctx.hold(given)
        with self.ctx.shielded():
            made = await asyncio.to_thread(self.make.converted, self.hub, code, self.web)
            key = self.ctx.hold(made.key.reveal())
            try:
                await self.ctx.put(store.GITHUB_APP_KEY, key)
            except Exception:
                again = AGAIN if self.replacing else ""
                raise github.Failed(UNKEPT.format(slug=made.slug, web=self.web, again=again)) from None
            try:
                await self.ctx.put(store.GITHUB_APP_ID, Secret(str(made.id)))
            except Exception:
                unkept = UNREPLACED_ID if self.replacing else UNKEPT_ID
                raise github.Failed(unkept.format(slug=made.slug, web=self.web)) from None
        install = f"{self.web}/apps/{made.slug}/installations/new"
        named = self.settings.get("github_username")
        user = named if isinstance(named, str) and named else None
        account = made.owner or user
        where = f"{account}'s account" if account else "the account GitHub made it under"
        said = MADE.format(slug=made.slug, install=install, where=where)
        if made.owner and user and made.owner.lower() != user.lower():
            said += ELSEWHERE.format(owner=made.owner, user=user)
        self.ctx.emit(EVENT, github.CONTROLLER, said, slug=made.slug, install=install, state="made")
        return said, install

    def form(self) -> str:
        """The page: one form that posts the App's manifest to GitHub, with this run's state."""
        action = f"{self.web}/settings/apps/new?state={self.state}"
        said = manifest(self.web, f"http://{LOOPBACK}:{self.port}{BACK}", f"agent-warehouse-{secrets.token_hex(3)}")
        return (
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>agent-warehouse: the GitHub App</title>'
            "</head><body><h1>The fleet's GitHub App</h1><p>GitHub makes the App this page sends it: make it there,"
            " and GitHub sends you back here.</p>"
            f'<form action="{html.escape(action)}" method="post">'
            f'<input type="hidden" name="manifest" value="{html.escape(said)}">'
            '<button type="submit">Make the App on GitHub</button></form></body></html>'
        )


@dataclass(frozen=True)
class Make:
    """The kind's work: the fleet's settings GitHub's addresses are read from, the client of the App's API for them,
    the loopback port the page and GitHub's redirect are served on, and how long the owner has, in seconds."""

    settings: Settings = unsettled
    client: Client = opened
    port: int = PORT
    wait: float = WAIT

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        replacing = asked(ctx.arguments)
        settings = await self.settings(ctx)
        api = str(settings.get("github_app_api_url") or github_app.API)
        web = website(api)
        try:
            hub = self.client(settings)
        except github.Failed:
            raise
        except Exception as error:
            raise github.Failed(UNUSABLE.format(api=api, why=error)) from None
        with hub:
            app = await kept(ctx)
            if app and not replacing:
                raise github.Failed(KEPT)
            flow = Flow(self, ctx, hub, settings, web, asyncio.get_running_loop().create_future(), app)
            try:
                server = await asyncio.start_server(flow.answer, LOOPBACK, self.port, limit=LINE_MOST)
            except OSError as error:
                raise github.Failed(BUSY.format(port=self.port, why=error.strerror or type(error).__name__)) from None
            async with server:
                flow.port = server.sockets[0].getsockname()[1]
                page = f"http://{LOOPBACK}:{flow.port}{flow.page}"
                said = WAITING.format(page=page, port=flow.port)
                ctx.emit(EVENT, github.CONTROLLER, said, page=page, state="waiting")
                stopped = asyncio.ensure_future(ctx.stopping.wait())
                try:
                    await asyncio.wait((flow.done, stopped), timeout=self.wait, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    stopped.cancel()
        if flow.refused > 1:
            more = flow.refused - 1
            ctx.emit(EVENT, github.CONTROLLER, MORE.format(more=more), state="refused", more=more)
        if flow.done.done():
            flow.done.result()
            return "succeeded"
        if ctx.stopping.is_set():
            return "cancelled"
        raise github.Failed(UNANSWERED.format(minutes=round(self.wait / 60), web=web))

    def converted(self, hub: GitHub, code: Secret, web: str) -> Made:
        """The App GitHub's API made of code, asked within CONVERT seconds; Failed in this kind's words, which never
        say the code."""
        from claude_vm.vendors.github import GitHubError, Refused
        from claude_vm.vendors.transport import TransportError

        try:
            return hub.converted(code, deadline=CONVERT)
        except Refused as refused:
            raise github.Failed(REFUSED.format(status=refused.status, web=web)) from None
        except (GitHubError, TransportError, ValueError) as error:
            raise github.Failed(UNCONVERTED.format(why=error, web=web)) from None


async def request(reader: asyncio.StreamReader) -> tuple[str, str]:
    """The method and target of one HTTP/1 request, its headers read and dropped; ValueError for any other."""
    method, target, version = (await reader.readline()).decode("latin-1").rstrip("\r\n").split(" ")
    if not version.startswith("HTTP/1."):
        raise ValueError(version)
    for _ in range(HEADERS_MOST):
        if await reader.readline() in (b"\r\n", b"\n", b""):
            return method, target
    raise ValueError(target)


async def kept(ctx: Context) -> bool:
    """Whether the key holder keeps an App's ID."""
    try:
        await ctx.secret(store.GITHUB_APP_ID)
    except Answered as refused:
        if refused.code == "secret.unset":
            return False
        raise
    return True


def asked(arguments: Mapping[str, object]) -> bool:
    """Whether the run replaces an App kept; Failed for any other argument."""
    if not set(arguments) <= {REPLACE} or not isinstance(arguments.get(REPLACE, False), bool):
        raise github.Failed(f"{names.MAKE_GITHUB_APP} takes {REPLACE} alone, true or false")
    return bool(arguments.get(REPLACE, False))


def website(api: str) -> str:
    """GitHub's web address for its API at api: github.com's for api.github.com's, an Enterprise server's own for its
    /api/v3, else the API's own address; Failed for one that is not https:// with a host and nothing after its path."""
    parts = urllib.parse.urlsplit(api.rstrip("/"))
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.query or parts.fragment:
        raise github.Failed("github_app_api_url is no https:// address of GitHub's API")
    if parts.netloc == GITHUB_API and not parts.path:
        return GITHUB_WEB
    return urllib.parse.urlunsplit(("https", parts.netloc, parts.path.removesuffix(ENTERPRISE_API), "", ""))


def manifest(web: str, back: str, name: str) -> str:
    """The App's manifest as GitHub takes it (X15): named name, private, its webhook off, contents to write and
    metadata to read, and GitHub's redirect to back."""
    return json.dumps(
        {
            "name": name,
            "url": web,
            "hook_attributes": {"url": HOOK, "active": False},
            "redirect_url": back,
            "public": False,
            "default_permissions": dict(PERMISSIONS),
            "default_events": [],
        },
        separators=(",", ":"),
    )


def shown(sentence: str) -> str:
    """sentence as the page shows it, escaped."""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>agent-warehouse: the GitHub App</title>'
        f"</head><body><p>{html.escape(sentence)}</p></body></html>"
    )


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant the job is opened with (starter.Grants): its kind, for the controller."""
    return (names.MAKE_GITHUB_APP, github.CONTROLLER) if method == names.MAKE_GITHUB_APP else None


make: Final = Make()
