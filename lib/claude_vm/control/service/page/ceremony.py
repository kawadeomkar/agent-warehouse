"""The ceremonies' screens and requests: /signin, /enrol and /unlock, served from the service's passkeys behind the
guard, with the page's static files (its stylesheet, its modules, the installed page's manifest, icons and service
worker) and /offline; and /join/<handle>/, a phone's or a computer's one-time link, its page and files under its own
path (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol

from claude_vm.control.keys.service import DEVICE_METHODS
from claude_vm.control.keys.service import UNLOCK as KEY_UNLOCK
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, controller, passkeys
from claude_vm.control.service.page import guard, session

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page
    from claude_vm.control.service.passkeys import Passkeys

STATIC: Final = Path(__file__).parent / "static"
KEPT: Final = tuple(Path(__file__).parent / "templates" / name for name in ("base.html", "offline.html"))
JOINED_FILES: Final = ("page.css", "ceremony.js")
FILES: Final = {
    "page.css": "text/css; charset=utf-8",
    "ceremony.js": "text/javascript; charset=utf-8",
    "shell.js": "text/javascript; charset=utf-8",
    "palette.js": "text/javascript; charset=utf-8",
    "runs.js": "text/javascript; charset=utf-8",
    "stream.js": "text/javascript; charset=utf-8",
    "dialog.js": "text/javascript; charset=utf-8",
    "push.js": "text/javascript; charset=utf-8",
    "sw.js": "text/javascript; charset=utf-8",
    "manifest.webmanifest": "application/manifest+json",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
}
WORKER: Final = "sw.js"
WORKER_SCOPE: Final = {"service-worker-allowed": "/"}
SHELL_CACHE: Final = b'"page-shell"'
JSON: Final = "application/json"
ENROLLING: Final = frozenset({"/enrol", "/enrol/begin", "/enrol/done", "/enrol/end"})
PENDING: Final = (
    b"Not admitted: this device has no passkey yet, so it is held to its enrolment. Make a fresh one-time link at your"
    b" computer or on a signed-in device's page and open it here: it takes this device's place. Or open this device's"
    b" own link again, if you still have it.\n"
)

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Posted = Callable[["Request", str], "int | None"]
Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]


class Joins(Protocol):
    """A phone's or a computer's one-time link: whether its handle is live and unused, and its one use, which ends
    pending, a device of the node with no passkey yet, where one is named."""

    async def joining(self, handle: str) -> bool: ...

    async def joined(
        self, handle: str, token: str, node: str, key: str | None, pending: str | None = None
    ) -> Mapping[str, object]: ...


def join_error(code: str) -> dict[str, object]:
    """The error object of a one-time link's refusal, in the API's shape; internal for a code no table of its holds."""
    known = controller.JOINS.get(code) or controller.ENROLMENT.get(code)
    if known is None:
        return passkeys.error(code)
    return {"code": known.number, "message": known.message, "data": {"code": code}}


def fields(body: bytes, wanted: tuple[str, ...]) -> dict[str, str] | None:
    """The members of a JSON object's body, exactly wanted and each a string; None otherwise."""
    try:
        members = api._members(api._parse(body))
    except api.Refused:
        return None
    if members is None or sorted(members) != sorted(wanted) or not all(isinstance(v, str) for v in members.values()):
        return None
    return {name: str(value) for name, value in members.items()}


class Gated:
    """app behind the guard, a link's device, its first passkey not enrolled, admitted to /enrol, the static files and
    the paths of a one-time link joining says is live alone, and told PENDING elsewhere."""

    def __init__(self, app: guard.App, held: Passkeys, joining: guard.Joining | None = None) -> None:
        self.app = app
        self.held = held
        self.joining = joining

    async def _joins(self, path: str) -> bool:
        found = guard.JOIN_PATH.fullmatch(path)
        return self.joining is not None and found is not None and await self.joining(found.group(1))

    async def __call__(self, scope: guard.Scope, receive: guard.Receive, send: guard.Send) -> None:
        path = str(scope.get("path", ""))
        device = scope.get("state", {}).get(guard.DEVICE)
        if scope["type"] == "http" and path not in ENROLLING and not path.startswith("/static/") and device is not None:
            if await self.held.pending(device) and not await self._joins(path):
                await send(
                    {"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain")]}
                )
                await send({"type": "http.response.body", "body": PENDING})
                return
        await self.app(scope, receive, send)


def worker(files: Mapping[str, bytes]) -> bytes:
    """files' sw.js with its cache named for what it keeps, the stylesheet and the offline page's templates, so that a
    release that changes either has every installed page install afresh."""
    kept = hashlib.sha256(files["page.css"] + b"".join(path.read_bytes() for path in KEPT)).hexdigest()[:16]
    return files[WORKER].replace(SHELL_CACHE, f'"page-shell-{kept}"'.encode())


def routes(page: Page, held: Passkeys, caller_of: Caller, posted: Posted) -> list[Route]:
    """The routes of held's ceremonies and, where page has joins, a one-time link's; caller_of reading a request's
    session and posted checking a POST's origin and type, as the rest of the page does."""
    from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import FORM, form, refusal, render

    files = {name: (STATIC / name).read_bytes() for name in FILES}
    files[WORKER] = worker(files)

    def refused(status: int) -> Response:
        return PlainTextResponse("Not admitted.\n" if status in (401, 403) else "Refused.\n", status)

    def who(request: Request) -> tuple[str, str]:
        state = request.scope["state"]
        return state[guard.DEVICE], state[guard.NODE]

    async def shown(request: Request, name: str, ceremony: str, *, themed: bool = True, **said: object) -> Response:
        device, _ = who(request)
        context = {"title": said.pop("title"), "ceremony": ceremony, "device": device, **said}
        return await render(request, name, context, active=None, themed=themed)

    def answered(result: Mapping[str, object], cookie: str | None = None) -> Response:
        return JSONResponse({"result": dict(result)}, headers=None if cookie is None else {"set-cookie": cookie})

    def failed(code: str) -> Response:
        return JSONResponse({"error": passkeys.error(code)})

    async def given(request: Request, wanted: tuple[str, ...]) -> dict[str, str] | Response:
        status = posted(request, JSON)
        if status is not None:
            return refused(status)
        found = fields(await request.body(), wanted)
        return refused(400) if found is None else found

    async def static(request: Request) -> Response:
        name = request.path_params["name"]
        if name not in files:
            return refused(404)
        return Response(files[name], media_type=FILES[name], headers=WORKER_SCOPE if name == WORKER else None)

    async def offline_page(request: Request) -> Response:
        return await shown(request, "offline.html", "", themed=False, title="Cannot reach the control VM")

    async def signin_page(request: Request) -> Response:
        device, _ = who(request)
        return await shown(request, "signin.html", passkeys.SIGNIN, title="Sign in", holds=await held.holds(device))

    async def begun(request: Request, purpose: str) -> Response:
        device, node = who(request)
        try:
            ceremony, options = await held.begin(purpose, device, node)
        except api.Refused as error:
            return failed(error.code)
        return answered({"ceremony": ceremony, "publicKey": options})

    async def signin_begin(request: Request) -> Response:
        body = await given(request, ())
        return body if not isinstance(body, dict) else await begun(request, passkeys.SIGNIN)

    async def signin_done(request: Request) -> Response:
        body = await given(request, ("ceremony", "response"))
        if not isinstance(body, dict):
            return body
        device, node = who(request)
        try:
            token = await held.signin(body["ceremony"], device, node, body["response"])
        except api.Refused as error:
            return failed(error.code)
        return answered({"device": device}, session.cookie(token))

    async def closed(request: Request) -> None:
        token = request.cookies.get(session.COOKIE)
        if token is not None:
            await session.closed(held.store, token)

    async def signout(request: Request) -> Response:
        if request.headers.getlist("content-type") != [FORM]:
            body = await given(request, ())
            if not isinstance(body, dict):
                return body
            await closed(request)
            return answered({}, session.ended())
        status = posted(request, FORM)
        if status is not None or form(await request.body(), ()) is None:
            return refused(400 if status is None else status)
        await closed(request)
        return RedirectResponse("/signin", 303, headers={"set-cookie": session.ended()})

    async def enrol_page(request: Request) -> Response:
        return await shown(request, "enrol.html", passkeys.ENROL, title="Add this device")

    async def enrol_begin(request: Request) -> Response:
        body = await given(request, ("link",))
        if not isinstance(body, dict):
            return body
        try:
            return answered(await held.opened(body["link"], who(request)[1]))
        except api.Refused as error:
            return failed(error.code)

    async def enrol_done(request: Request) -> Response:
        body = await given(request, ("link", "registration", "response"))
        if not isinstance(body, dict):
            return body
        try:
            device, token = await held.enrolled(body["link"], who(request)[1], body["registration"], body["response"])
        except api.Refused as error:
            return failed(error.code)
        return answered({"device": device}, session.cookie(token))

    async def enrol_end(request: Request) -> Response:
        body = await given(request, ("link",))
        if not isinstance(body, dict):
            return body
        return answered({"ended": await held.ended(body["link"], who(request)[1])})

    async def join_page(request: Request) -> Response:
        templates = request.app.state.templates
        return templates.TemplateResponse(request, "join.html", {"title": "Add this device", "ceremony": "join"})

    async def join_file(request: Request) -> Response:
        name = request.url.path.rpartition("/")[2]
        return Response(files[name], media_type=FILES[name])

    async def join_open(request: Request) -> Response:
        status = posted(request, JSON)
        if status is not None:
            return refused(status)
        body = await request.body()
        found = fields(body, ("link", "key")) or fields(body, ("link",))
        if found is None or page.joins is None:
            return refused(400)
        state = request.scope["state"]
        device, node = state[guard.DEVICE], state[guard.NODE]
        if device is not None and not await held.pending(device):
            caller = api.Caller(frozenset(), None, Role.SERVICE, device)
            await page.act(caller, controller.JOIN, controller.JOIN_DEVICE, f"node:{node}")
            return JSONResponse({"error": join_error(controller.JOIN_DEVICE)})
        handle = request.path_params["handle"]
        try:
            made = await page.joins.joined(handle, found["link"], node, found.get("key"), device)
        except api.Refused as error:
            return JSONResponse({"error": join_error(error.code)})
        return answered(made)

    async def unlock_page(request: Request) -> Response:
        if await caller_of(request) is None:
            return RedirectResponse("/signin", 303)
        return await shown(request, "unlock.html", passkeys.UNLOCK, title="Unlock", sealed=await held.sealed())

    async def unlocker(request: Request) -> Response | None:
        caller = await caller_of(request)
        if caller is None or caller.device is None:
            return refused(401)
        kind = await page.admission.kind(caller.device)
        return None if kind is not None and KEY_UNLOCK in DEVICE_METHODS[kind] else refused(403)

    async def unlock_begin(request: Request) -> Response:
        stopped = await unlocker(request)
        body = await given(request, ()) if stopped is None else stopped
        return body if not isinstance(body, dict) else await begun(request, passkeys.UNLOCK)

    async def unlock(request: Request) -> Response:
        stopped = await unlocker(request)
        body = await given(request, ("ceremony", "response", "passphrase")) if stopped is None else stopped
        if not isinstance(body, dict):
            return body
        device, node = who(request)
        try:
            await held.unlocked(body["ceremony"], device, node, body["response"], body["passphrase"])
        except api.Refused as error:
            known = error.code in passkeys.REFUSALS or error.code in approvals.REFUSALS
            return failed(error.code) if known else JSONResponse({"error": refusal(error.code)})
        return answered({"sealed": False})

    return [
        Route("/static/{name}", static, methods=["GET"]),
        Route("/offline", offline_page, methods=["GET"]),
        Route("/signin", signin_page, methods=["GET"]),
        Route("/signin/begin", signin_begin, methods=["POST"]),
        Route("/signin/done", signin_done, methods=["POST"]),
        Route("/signout", signout, methods=["POST"]),
        Route("/enrol", enrol_page, methods=["GET"]),
        Route("/enrol/begin", enrol_begin, methods=["POST"]),
        Route("/enrol/done", enrol_done, methods=["POST"]),
        Route("/enrol/end", enrol_end, methods=["POST"]),
        Route("/unlock", unlock_page, methods=["GET"]),
        Route("/unlock/begin", unlock_begin, methods=["POST"]),
        Route("/unlock", unlock, methods=["POST"]),
        Route("/join/{handle}/", join_page, methods=["GET"]),
        *(Route(f"/join/{{handle}}/{name}", join_file, methods=["GET"]) for name in JOINED_FILES),
        Route("/join/{handle}/open", join_open, methods=["POST"]),
    ]
