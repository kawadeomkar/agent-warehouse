"""The GitHub App's making at a controller's client (§16.11), `aw control app [--replace]`: a page on this computer's
loopback whose one form posts the manifest the controller's start said to GitHub with a state kept here alone, its
SHA-256 handed to the start; and GitHub's redirect back to it, whose state is checked here and handed with the code to
the controller's complete as its one input. The client waits for the person while it serves the page; no job of the
controller's does."""

from __future__ import annotations

import hashlib
import hmac
import html
import secrets
import time
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from typing import IO, TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import github
from claude_vm.control.job.github_manifest import BACK, DIGEST, EVENT, FRESH, HANDED, LOOPBACK, PORT, REPLACE, handed
from claude_vm.schema import printer
from claude_vm.schema.printer import Line
from claude_vm.secret import Secret

if TYPE_CHECKING:
    import asyncio
    from pathlib import Path

    from claude_vm.control.client import control, state, transport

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
REQUEST_ID: Final = "request_id"
INPUT_PUT: Final = "input.put"
REPLACE_ALONE: Final = "error: --replace is a word of app's, the GitHub App it replaces: nothing was asked"
JOBLESS: Final = "the controller answered {method} with no job's ID"
START_LOST: Final = (
    "the connection to the controller ended after {method} was asked, and its job is not known here: no App is made;"
    " ask again"
)
UNFOLLOWED: Final = "the controller's job {job} ({method}) was not followed to its end ({why})"
ENDED: Final = "the controller's job {job} ({method}) ended {state}: {why}"
UNSAID: Final = "the controller's job {job} ({method}) succeeded and said nothing of the App"
UNMADE: Final = ": no App is made"
UNKEPT: Final = ", so it keeps no App: delete the App GitHub made at {web}/settings/apps, then make it again"
UNKNOWN: Final = (
    ": whether the controller keeps the App is not known here; where it does not, delete the App GitHub made at"
    " {web}/settings/apps, then make it again"
)
REFUSED: Final = "the controller refused {method}: {message}"
UNCONFIRMED: Final = (
    "the state with GitHub's code was sent to the controller's complete, and whether it got there is not known ({why})"
)
AGAIN: Final = "{again} says whether the controller keeps the App"
UNHANDED: Final = (
    "the state with GitHub's code did not reach the controller's complete ({why}), so it keeps no App: delete the App"
    " GitHub made at {web}/settings/apps, then make it again"
)
STOPPED: Final = (
    "Stopped: the controller completes no App of this run's; an App made at GitHub's page since is left there, to"
    " delete at its settings' Apps"
)
HANDED_STOPPED: Final = (
    "Stopped: the controller's complete was handed GitHub's code and may keep the App all the same; where it does not,"
    " delete the App GitHub made at {web}/settings/apps"
)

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


class Asking:
    """The controller's start and complete as made() awaits them, each asked with a request_id of its own and its job
    followed to its end: the start's form and manifest, the complete's install page, what it said kept in said. The
    start waits for its approval where acting's controller asks one (a replace), its session then closed; the complete
    is asked on a new one and handed its input on the key holder's input channel (opened) first, handed true from that
    call on and unknown once a sentence says whether the App is kept is not known here."""

    def __init__(self, acting: control._Acting, opened: control.Opened, replace: bool) -> None:
        self.acting, self.opened, self.replace = acting, opened, replace
        self.said = ""
        self.web = ""
        self.handed = False
        self.unknown = False

    async def start(self, digest: str, port: int) -> tuple[str, str]:
        from claude_vm.control.client import control

        params = {DIGEST: digest, PORT: port, REPLACE: self.replace, REQUEST_ID: secrets.token_hex(16)}
        try:
            answer = control.acted(self.acting, names.MAKE_GITHUB_APP, params)
        finally:
            self.acting.close()
        if answer is None:
            raise github.Failed(START_LOST.format(method=names.MAKE_GITHUB_APP))
        job = self.job(answer, names.MAKE_GITHUB_APP)
        data, _ = self.followed(job, names.MAKE_GITHUB_APP, "started")
        form, manifest = data.get("form"), data.get("manifest")
        if not isinstance(form, str) or not isinstance(manifest, str):
            raise github.Failed(UNSAID.format(job=job, method=names.MAKE_GITHUB_APP) + UNMADE)
        self.web = website(form)
        return form, manifest

    async def complete(self, given: Secret) -> str:
        from claude_vm.control.client import transport

        method = names.COMPLETE_GITHUB_APP
        try:
            answer = self.acting.open().call(method, {REQUEST_ID: secrets.token_hex(16)})
        except transport.Answered as answered:
            self.acting.drop()
            raise github.Failed(REFUSED.format(method=method, message=answered.message) + self.left(method)) from None
        except transport.Lost as lost:
            self.acting.drop()
            raise github.Failed(UNHANDED.format(why=lost.why, web=self.web)) from None
        job = self.job(answer, method)
        try:
            session = self.opened(self.acting.controller, self.acting.control_dir)
            try:
                self.handed = True
                session.call(INPUT_PUT, {"job_id": job, "name": HANDED, "value": given.reveal()})
            finally:
                session.close()
        except transport.Answered as answered:
            raise github.Failed(UNHANDED.format(why=answered.message, web=self.web)) from None
        except transport.Lost as lost:
            if not self.handed:
                raise github.Failed(UNHANDED.format(why=lost.why, web=self.web)) from None
            raise github.Failed(UNCONFIRMED.format(why=lost.why) + self.left(method)) from None
        data, self.said = self.followed(job, method, "made")
        install = data.get("install")
        if not isinstance(install, str):
            raise github.Failed(UNSAID.format(job=job, method=method) + self.left(method))
        return install

    def left(self, method: str) -> str:
        """What a failure of method leaves: no App for the start's; for the complete's, the App GitHub made named, kept
        by the controller nowhere where its input was never handed, and else not known here (unknown then true)."""
        if method == names.MAKE_GITHUB_APP:
            return UNMADE
        self.unknown = self.handed
        return (UNKNOWN if self.handed else UNKEPT).format(web=self.web)

    def job(self, answer: object, method: str) -> str:
        found = answer.get("id") if isinstance(answer, dict) else None
        if not isinstance(found, str):
            raise github.Failed(JOBLESS.format(method=method) + self.left(method))
        return found

    def followed(self, job: str, method: str, stage: str) -> tuple[Mapping[str, object], str]:
        """job followed to its end on connections of its own: the data and text of its App's event of stage; Failed
        where it ends otherwise, said by the job's own why with left's clause where that names no <web>/settings/apps;
        KeyboardInterrupt where it ends cancelled or a second Ctrl-C stops following."""
        from claude_vm.control.client import follow

        acting = self.acting
        events: list[Mapping[str, object]] = []
        sessions: list[transport.Session] = []

        def reopen() -> transport.Session:
            sessions.append(acting.connect(acting.controller, acting.control_dir))
            return sessions[-1]

        try:
            ended = follow.follow(
                job, events.append, reopen, say=lambda line: print(line, file=acting.err), sleep=acting.sleep
            )
        finally:
            for each in sessions:
                each.close()
        if ended.stopped or ended.state == "cancelled":
            raise KeyboardInterrupt
        if ended.skewed:
            raise github.Failed(ended.skewed.removeprefix("error: ") + self.left(method))
        if ended.lost:
            raise github.Failed(UNFOLLOWED.format(job=job, method=method, why=ended.lost) + self.left(method))
        told = [each for each in events if each.get("kind") == EVENT and _data(each).get("state") == stage]
        if ended.state == "succeeded" and told:
            return _data(told[-1]), str(told[-1].get("text") or "")
        if ended.state == "succeeded":
            raise github.Failed(UNSAID.format(job=job, method=method) + self.left(method))
        ends = [str(each.get("text")) for each in events if each.get("kind") == "end" and not each.get("machine")]
        why = (ends[-1] if ends else "").removeprefix(f"{github.Failed.__name__}: ") or "it said no more"
        named = method == names.MAKE_GITHUB_APP or f"{self.web}/settings/apps" in why
        said = ENDED.format(job=job, method=method, state=ended.state, why=why)
        raise github.Failed(said if named else said + self.left(method))


def again() -> str:
    """AGAIN as said: the command that says whether the controller keeps the App."""
    return printer.said(AGAIN, {"again": Line("control", {"word": "app"}, host_flag="")})


def _data(event: Mapping[str, object]) -> Mapping[str, object]:
    data = event.get("data")
    return data if isinstance(data, dict) else {}


def asked(
    controller: state.Controller,
    control_dir: Path,
    replace: bool,
    *,
    connect: control.Connect,
    opened: control.Opened,
    out: IO[str],
    err: IO[str],
    browse: control.Browse | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    served: float = SERVED,
) -> int:
    """control's word app: the fleet's GitHub App made (made()), or with replace the kept one replaced once a person
    approves it, the complete's sentence said on out and every other line on err: the exit status. Its loop is no
    asyncio.run's: a Ctrl-C, or a job of either it follows ended cancelled, exits cancelled, said by STOPPED, or by
    HANDED_STOPPED once the complete's input is put, no task it ended logged; in the approval's wait, control's own.
    Where the App may be kept, AGAIN follows."""
    import asyncio
    import contextlib

    from claude_vm.control.client import control
    from claude_vm.schema.words import EXITS

    acting = control._Acting(controller, control_dir, connect, sleep, clock, err, browse)
    asking = Asking(acting, opened, replace)
    loop = asyncio.new_event_loop()
    task = loop.create_task(made(asking.start, asking.complete, lambda line: print(line, file=err), served=served))
    try:
        install = loop.run_until_complete(task)
    except control.Ended as ended:
        return ended.status
    except github.Failed as failed:
        print(f"error: {failed}", file=err)
        if asking.unknown:
            print(again(), file=err)
        return EXITS["failed"]
    except KeyboardInterrupt:
        loop.set_exception_handler(lambda _loop, _context: None)
        if not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                loop.run_until_complete(task)
        print(HANDED_STOPPED.format(web=asking.web) if asking.handed else STOPPED, file=err)
        if asking.handed:
            print(again(), file=err)
        return EXITS["cancelled"]
    finally:
        loop.close()
        acting.close()
    print(asking.said or install, file=out)
    return EXITS["done"]
