"""The GitHub App's making at a controller's client (§16.11): a page on this computer's loopback whose one form posts
the manifest the controller's start said to GitHub with a state kept here alone, its SHA-256 handed to the start; and
GitHub's redirect back to it, whose state is checked here and handed with the code to the controller's complete. The
client waits for the person while it serves the page; no job of the controller's does."""

from __future__ import annotations

import hashlib
import hmac
import html
import secrets
import urllib.parse
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Final

from claude_vm.control.job import github
from claude_vm.control.job.github_manifest import BACK, FRESH, LOOPBACK, handed
from claude_vm.secret import Secret

if TYPE_CHECKING:
    import asyncio

SERVED: Final = float(FRESH)
READ: Final = 10.0
LINE_MOST: Final = 8192
HEADERS_MOST: Final = 64
NONCE_BYTES: Final = 24
WAITING: Final = (
    "open {page} in a browser on this computer and make the App at GitHub's page it posts to: GitHub sends the browser"
    " back here, and the controller completes the App"
)
OTHER: Final = "this redirect is not the one of this page, its state another: nothing is made of it"
MORE: Final = "{more} more redirects of another state were refused, none of them said"
CODELESS: Final = "GitHub's redirect brought no code: nothing is made of it"
TAKEN: Final = "the App of this page is handed to the controller already: nothing more is made of this redirect"
UNASKED: Final = "this page answers its own address and GitHub's redirect alone"
UNREAD: Final = "this page did not read that request"
BUSY: Final = "this computer's port {port} on its loopback is not free ({why}): no App is made"
UNANSWERED: Final = (
    "GitHub's redirect did not come back within {minutes} minutes, so the controller completed no App: an App made at"
    " GitHub's page since is left at {web}/settings/apps, to delete there; make it again, the owner at GitHub's page"
)
BROKEN: Final = (
    "the controller's complete of the App ended in {kind}, so its key may not be kept: unless a mint works, delete the"
    " App GitHub made at {web}/settings/apps, then make it again"
)
FORM: Final = "/settings/apps/new"

Start = Callable[[str, int], Awaitable[tuple[str, str]]]
Complete = Callable[[Secret], Awaitable[str]]
Say = Callable[[str], None]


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


class Page:
    """One making's page and GitHub's redirect to it: complete hands the state with the code to the controller and
    answers the App's install page, say tells the person; the form and manifest are the start's, the state and the
    page's path this page's own; done once the controller's complete has ended."""

    def __init__(self, complete: Complete, say: Say, done: asyncio.Future[str]) -> None:
        self.complete, self.say, self.done = complete, say, done
        self.state = secrets.token_urlsafe(NONCE_BYTES)
        self.page = "/" + secrets.token_urlsafe(NONCE_BYTES)
        self.form, self.manifest, self.web = "", "", ""
        self.taken = False
        self.refused = 0

    @property
    def digest(self) -> str:
        """The SHA-256 of the state, in hexadecimal, which the start is handed in its place."""
        return hashlib.sha256(self.state.encode()).hexdigest()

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
        """The answer to method at target: the page at its own path; GitHub's redirect of this page's state handed to
        the controller once, its failure answered; any other refused, the first redirect of another state said and the
        rest counted."""
        try:
            parts = urllib.parse.urlsplit(target)
        except ValueError:
            return Answer(HTTPStatus.BAD_REQUEST, shown(UNREAD))
        if method != "GET":
            return Answer(HTTPStatus.METHOD_NOT_ALLOWED, shown(UNASKED))
        if parts.path == self.page and not parts.query and self.form:
            return Answer(HTTPStatus.OK, self.drawn())
        if parts.path != BACK:
            return Answer(HTTPStatus.NOT_FOUND, shown(UNASKED))
        query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
        state, code = query.get("state", []), query.get("code", [])
        if len(state) != 1 or not hmac.compare_digest(state[0].encode(), self.state.encode()):
            self.refused += 1
            if self.refused == 1:
                self.say(OTHER)
            return Answer(HTTPStatus.BAD_REQUEST, shown(OTHER))
        if len(code) != 1 or not code[0]:
            return Answer(HTTPStatus.BAD_REQUEST, shown(CODELESS))
        if self.taken:
            return Answer(HTTPStatus.CONFLICT, shown(TAKEN))
        self.taken = True
        try:
            install = await self.complete(handed(self.state, code[0]))
        except github.Failed as failed:
            self.done.set_exception(failed)
            return Answer(HTTPStatus.BAD_GATEWAY, shown(str(failed)))
        except Exception as error:
            broken = github.Failed(BROKEN.format(kind=type(error).__name__, web=website(self.form)))
            self.done.set_exception(broken)
            return Answer(HTTPStatus.BAD_GATEWAY, shown(str(broken)))
        self.done.set_result(install)
        return Answer(HTTPStatus.SEE_OTHER, shown(install), install)

    def drawn(self) -> str:
        """The page: one form that posts the start's manifest to GitHub, with this page's state."""
        action = f"{self.form}?state={self.state}"
        return (
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>agent-warehouse: the GitHub App</title>'
            "</head><body><h1>The fleet's GitHub App</h1><p>GitHub makes the App this page sends it: make it there,"
            " and GitHub sends you back here.</p>"
            f'<form action="{html.escape(action)}" method="post">'
            f'<input type="hidden" name="manifest" value="{html.escape(self.manifest)}">'
            '<button type="submit">Make the App on GitHub</button></form></body></html>'
        )


async def made(start: Start, complete: Complete, say: Say, port: int = 0, served: float = SERVED) -> str:
    """The App made: the page served on port of this computer's loopback (any free one for 0), the controller's start
    handed the state's digest and that port, the page said, and GitHub's redirect awaited for served seconds, then
    handed on to complete, awaited to its end: the App's install page. Failed where the port is taken, the start or the
    complete fails, or no redirect comes."""
    import asyncio

    page = Page(complete, say, asyncio.get_running_loop().create_future())
    try:
        server = await asyncio.start_server(page.answer, LOOPBACK, port, limit=LINE_MOST)
    except OSError as error:
        raise github.Failed(BUSY.format(port=port, why=error.strerror or type(error).__name__)) from None
    async with server:
        bound = server.sockets[0].getsockname()[1]
        page.form, page.manifest = await start(page.digest, bound)
        page.web = page.form
        say(WAITING.format(page=f"http://{LOOPBACK}:{bound}{page.page}"))
        try:
            return await asyncio.wait_for(asyncio.shield(page.done), served)
        except TimeoutError:
            if page.taken:
                return await page.done
            raise github.Failed(UNANSWERED.format(minutes=round(served / 60), web=website(page.form))) from None
        finally:
            if page.refused > 1:
                say(MORE.format(more=page.refused - 1))


async def request(reader: asyncio.StreamReader) -> tuple[str, str]:
    """The method and target of one HTTP/1 request, its headers read and dropped; ValueError for any other."""
    method, target, version = (await reader.readline()).decode("latin-1").rstrip("\r\n").split(" ")
    if not version.startswith("HTTP/1."):
        raise ValueError(version)
    for _ in range(HEADERS_MOST):
        if await reader.readline() in (b"\r\n", b"\n", b""):
            return method, target
    raise ValueError(target)


def website(form: str) -> str:
    """GitHub's web address the start's form is at."""
    return form.removesuffix(FORM)


def shown(sentence: str) -> str:
    """sentence as the page shows it, escaped."""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>agent-warehouse: the GitHub App</title>'
        f"</head><body><p>{html.escape(sentence)}</p></body></html>"
    )
