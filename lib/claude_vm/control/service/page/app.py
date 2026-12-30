"""The page's application behind the guard: a session read from its cookie and its node, a POST taken only with the
exact Origin and Sec-Fetch-Site, every request of a method served by the API's one dispatch, a value posted for the
key holder handed on and kept nowhere (a secret only at the repeat that spends its approval), a job's events
streamed, the guard's refusals audited, and one template environment (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import functools
import time
import urllib.parse
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol, cast

from claude_vm.control.keys.service import DEVICE_METHODS, ERRORS, INPUT_PUT, PUT
from claude_vm.control.names import Role
from claude_vm.control.service import api, controls, credentials
from claude_vm.control.service.audit import ADMITTED
from claude_vm.control.service.holder import Names
from claude_vm.control.service.inbox import READ as INBOX
from claude_vm.control.service.jobs import FOLLOW, REQUEST_ID, UNKNOWN
from claude_vm.control.service.page import (
    ceremony,
    control,
    deleting,
    fleetwide,
    guard,
    inbox,
    operations,
    runs,
    screens,
    search,
    session,
    shell,
    stream,
    tasks,
)

if TYPE_CHECKING:
    import jinja2
    from starlette.requests import Request
    from starlette.responses import Response

    from claude_vm.control.service.admission import Admission
    from claude_vm.control.service.jobs import Jobs
    from claude_vm.control.service.listing import Renewal
    from claude_vm.control.service.passkeys import Passkeys
    from claude_vm.control.service.signins import Signins

TEMPLATES: Final = Path(__file__).parent / "templates"
BODY_MOST: Final = 1 << 16
FIELDS_MOST: Final = 8
FORM: Final = "application/x-www-form-urlencoded"
JSON: Final = "application/json"
EVENTS: Final = "text/event-stream"
SAME_ORIGIN: Final = "same-origin"
INTERNAL: Final = "internal"
BUSY: Final = 429
CALLER: Final = "aw.caller"
POLL: Final = 30.0
TALLY_WAIT: Final = 0.5

Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]


class Keys(Protocol):
    """Where a value posted to the page goes: the key holder's secret.put and input.put."""

    async def put(self, name: str, value: str) -> None: ...

    async def input(self, job: str, name: str, value: str) -> None: ...


@dataclass(frozen=True)
class Page:
    """What the page serves from: the control VM's name, the API, admission, the jobs, the key holder, the trail's act
    for what the page serves itself, whois, the stream's beat, the fault hook, the streams open, the passkeys, the
    attention list, a run's sign-in attempts, how soon to paste Claude's code, the hosts, the key holder's names, the
    one-time links, whether a secret's replace waits approved, push.public's key and GitHub's login's newest renewal,
    each None not served; the clock; the seconds between the Inbox's polls, and the most a shell waits on its count."""

    name: str
    api: api.Api
    admission: Admission
    jobs: Jobs
    holder: Keys
    act: Act
    whois: Callable[[str], Awaitable[str | None]]
    heartbeat: float = stream.HEARTBEAT
    fault: Callable[[str, BaseException], None] | None = None
    streams: stream.Streams = field(default_factory=stream.Streams)
    passkeys: Passkeys | None = None
    attention: screens.Listed | None = None
    signins: Signins | None = None
    code_seconds: Callable[[], Awaitable[int]] | None = None
    hosts: Callable[[], Awaitable[Sequence[str] | None]] | None = None
    held: Callable[[], Awaitable[Names | None]] | None = None
    joins: ceremony.Joins | None = None
    ready: credentials.Ready | None = None
    push_key: str | None = None
    renewed: Callable[[], Awaitable[Renewal | None]] | None = None
    clock: Callable[[], float] = time.time
    poll: float = POLL
    tally_wait: float = TALLY_WAIT


def refusal(code: str) -> dict[str, object]:
    """The error object of a code the key holder answers, in the API's shape; internal for a code it has not got."""
    known = ERRORS.get(code)
    if known is None:
        return refusal(INTERNAL)
    return {"code": known.number, "message": known.message, "data": {"code": code}}


def environment(folder: Path = TEMPLATES) -> jinja2.Environment:
    """The one template environment: autoescape on for every template, whatever its name, an undefined value an error,
    and machine_path, delete_path, fleet_path, run_path, runs_path, approval_path, refuse_path, operation_path,
    settings_path, icon_href and group_href, the only ways a template names a path of the page's, a fragment of the
    shell's sprite or a section of /settings, that holds a value."""
    import jinja2

    made = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(folder)),
        autoescape=True,
        undefined=jinja2.StrictUndefined,
        auto_reload=False,
    )
    cast("dict[str, object]", made.globals)["machine_path"] = screens.path
    cast("dict[str, object]", made.globals)["delete_path"] = screens.delete_path
    cast("dict[str, object]", made.globals)["fleet_path"] = screens.fleet_path
    cast("dict[str, object]", made.globals)["run_path"] = runs.path
    cast("dict[str, object]", made.globals)["runs_path"] = runs.runs_path
    cast("dict[str, object]", made.globals)["approval_path"] = runs.approval_path
    cast("dict[str, object]", made.globals)["refuse_path"] = runs.refuse_path
    cast("dict[str, object]", made.globals)["operation_path"] = operations.path
    cast("dict[str, object]", made.globals)["settings_path"] = fleetwide.settings_path
    cast("dict[str, object]", made.globals)["icon_href"] = shell.icon_href
    cast("dict[str, object]", made.globals)["group_href"] = fleetwide.group_href
    return made


async def render(
    request: Request,
    name: str,
    context: Mapping[str, object],
    *,
    active: shell.Nav | None,
    code: int = 200,
    back: str | None = None,
    themed: bool = True,
    tally: tuple[int, bool] | None = None,
) -> Response:
    """The template name drawn for request with context, in the theme its view cookie names (auto where not themed):
    in the shell under the nav item active, with the session's device as the guard found it, its view, time left and
    counts (shelled, the Inbox's tally where the screen read it), its view's forms going back to back or the request's
    own path, or, where active is None, a bare page with no Shell built and nothing read."""
    drawn = dict(context)
    seen = shell.view(shell.sent(request.headers.get("cookie")))
    drawn["theme"] = seen.theme if themed else "auto"
    if active is not None:
        drawn["shell"] = await shelled(request, active, seen, back, tally)
    return request.app.state.templates.TemplateResponse(request, name, drawn, status_code=code)


async def _tallied(page: Page, caller: api.Caller | None) -> tuple[int, bool]:
    """The Inbox's tally read within page.tally_wait, so that a slow key holder holds no page; (0, False) past it, the
    poll filling it in (§16.11)."""
    import asyncio

    try:
        return await asyncio.wait_for(shell.tallied(page.api, caller, INBOX), page.tally_wait)
    except TimeoutError:
        return 0, False


async def shelled(
    request: Request, active: shell.Nav, seen: shell.View, back: str | None, tally: tuple[int, bool] | None = None
) -> shell.Shell:
    """request's Shell in the view seen: the page to go back to, back or the request's own path, and, of the caller
    caller_of found, the session's time left by the page's clock, the jobs running and the Inbox's tally (tally, else
    read) where it may read them, polled where it may; the fleet's hosts, from the fleet the deploy reads, where it has
    two or more, and the one of them ?host= names."""
    page: Page = request.app.state.page
    caller = request.scope["state"].get(CALLER)
    query = request.url.query
    here = request.url.path + (f"?{query}" if query else "") if back is None else back
    here = shell.back(here, functools.partial(routed, request))
    minutes, warn = shell.left(None if caller is None else caller.expires_at, page.clock())
    running = await shell.counted(page.api, caller, controls.RUNNING, "jobs")
    polled = caller is not None and shell.may(caller, INBOX)
    waits, capped = (tally or await _tallied(page, caller)) if polled else (0, False)
    device = request.scope["state"][guard.DEVICE]
    found = None if page.hosts is None else await page.hosts()
    hosts = tuple(found) if found is not None and len(found) > 1 else ()
    scope = screens.scope(request.query_params.get("host"), hosts)
    commands = seen.commands == "on"
    poll = page.poll if polled else 0
    return shell.Shell(
        active, device, commands, seen.theme, here, minutes, warn, running, hosts, scope, waits, capped, poll
    )


def routed(request: Request, path: str) -> bool:
    """Whether request's application serves path to a GET, by the route that matches it whole."""
    from starlette.routing import Match

    scope = {"type": "http", "path": path, "root_path": "", "method": "GET"}
    return any(route.matches(scope)[0] is Match.FULL for route in request.app.routes)


def form(
    body: bytes, wanted: tuple[str, ...] | Callable[[Mapping[str, str]], tuple[str, ...]]
) -> dict[str, str] | None:
    """The fields of a form's body, each of wanted given once and no other, wanted being the names or what gives them
    from the fields; None otherwise."""
    try:
        pairs = urllib.parse.parse_qsl(
            body.decode("ascii"), keep_blank_values=True, strict_parsing=True, max_num_fields=FIELDS_MOST
        )
    except (UnicodeDecodeError, ValueError):
        return None
    given = dict(pairs)
    names = wanted(given) if callable(wanted) else wanted
    return given if len(pairs) == len(given) and sorted(given) == sorted(names) else None


def application(page: Page) -> guard.App:
    """The page's ASGI application, the guard outermost."""
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
    from starlette.routing import Route
    from starlette.templating import Jinja2Templates

    origin = f"https://{page.name}"

    def refused(status: int) -> Response:
        return PlainTextResponse("Not admitted.\n" if status in (401, 403) else "Refused.\n", status)

    async def caller_of(request: Request) -> api.Caller | None:
        token = request.cookies.get(session.COOKIE)
        held = None if token is None else session.digest(token)
        caller = None if held is None else await page.admission.page(held, request.scope["state"][guard.NODE])
        request.scope["state"][CALLER] = caller
        return caller

    def posted(request: Request, kind: str) -> int | None:
        if request.headers.getlist("origin") != [origin] or request.headers.getlist("sec-fetch-site") != [SAME_ORIGIN]:
            return 403
        return None if request.headers.getlist("content-type") == [kind] else 415

    async def call(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, JSON)
        if status is not None:
            return refused(status)
        try:
            params = api._parse(await request.body())
        except api.Refused as error:
            return JSONResponse({"error": page.api.error(error.code)})
        return JSONResponse(await page.api.dispatch(api.Request(request.path_params["method"], params), caller))

    async def viewed(request: Request) -> Response:
        if await caller_of(request) is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        given = form(await request.body(), shell.switched)
        was = shell.view(shell.sent(request.headers.get("cookie")))
        chose = None if given is None else shell.chosen(given.get("cmd", was.commands), given.get("theme", was.theme))
        if given is None or chose is None:
            return refused(400)
        went = shell.back(given["back"], functools.partial(routed, request))
        return RedirectResponse(went, 303, headers={"set-cookie": shell.view_cookie(chose)})

    async def replaced(caller: api.Caller, name: str, value: str, asking: str) -> dict[str, object] | None:
        if name not in credentials.entries():
            outcome = "secret.unknown"
        elif not credentials.fits(name, value):
            outcome = "secret.value"
        elif page.ready is None or not await page.ready(caller, name, asking):
            outcome = "secret.unapproved"
        else:
            params = {credentials.NAME: name, REQUEST_ID: asking}
            spent = await page.api.dispatch(api.Request(credentials.REPLACE, params), caller)
            return None if "result" in spent else spent
        await page.act(caller, PUT, outcome, None)
        return {"error": refusal(outcome)}

    async def handed(request: Request, method: str, wanted: tuple[str, ...]) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        kind = None if caller.device is None else await page.admission.kind(caller.device)
        if kind is None or method not in DEVICE_METHODS[kind]:
            return refused(403)
        given = form(await request.body(), wanted)
        if given is None or (method == PUT and not given["value"]):
            return refused(400)
        if method == PUT:
            unspent = await replaced(caller, given["name"], given["value"], given[REQUEST_ID])
            if unspent is not None:
                return JSONResponse(unspent)
        try:
            if method == PUT:
                await page.holder.put(given["name"], given["value"])
            else:
                await page.holder.input(given["job_id"], given["name"], given["value"])
            outcome = ADMITTED
        except api.Refused as error:
            outcome = error.code
        except Exception as error:
            outcome = INTERNAL
            if page.fault is not None:
                page.fault(method, error)
        await page.act(caller, method, outcome, given["name"] if outcome == ADMITTED else None)
        return JSONResponse({"result": {}} if outcome == ADMITTED else {"error": refusal(outcome)})

    async def streamed(request: Request, device: str, job: str, after: int, whole: bool) -> AsyncGenerator[bytes]:
        holding = page.streams.open(device, job)
        if holding is None:
            return
        page.admission.hold(device, holding)

        async def admitted() -> bool:
            return await caller_of(request) is not None

        state = functools.partial(page.jobs.state, job)
        frames = stream.frames(page.jobs.follow(job, after, whole), state, admitted, holding.closed, page.heartbeat)
        try:
            async for chunk in frames:
                yield chunk
        finally:
            await frames.aclose()
            page.admission.drop(device, holding)
            page.streams.left(device, holding)

    async def events(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        job = request.path_params["job_id"]
        after = stream.cursor(request.query_params.get("after"), request.headers.get("last-event-id"))
        if FOLLOW not in caller.methods:
            return refused(403)
        if after is None:
            return refused(400)
        why = await page.jobs.followable(job, caller)
        if why is not None or caller.device is None:
            return refused(404 if why == UNKNOWN else 403)
        if page.streams.held(caller.device) >= page.streams.most:
            return refused(BUSY)
        whole = await page.jobs.whole(job, caller)
        return StreamingResponse(streamed(request, caller.device, job, after, whole), media_type=EVENTS)

    routes = [
        Route("/call/{method}", call, methods=["POST"]),
        Route("/secret", functools.partial(handed, method=PUT, wanted=("name", "value", REQUEST_ID)), methods=["POST"]),
        Route(
            "/input", functools.partial(handed, method=INPUT_PUT, wanted=("job_id", "name", "value")), methods=["POST"]
        ),
        Route("/jobs/{job_id}/events", events, methods=["GET"]),
        Route("/view", viewed, methods=["POST"]),
    ]
    if page.passkeys is not None:
        routes.extend(ceremony.routes(page, page.passkeys, caller_of, posted))
    routes.extend(screens.routes(page, caller_of, posted, page.clock))
    routes.extend(control.routes(page, caller_of, page.clock))
    routes.extend(tasks.routes(page, caller_of, posted, refused))
    routes.extend(deleting.routes(page, caller_of, posted, page.clock))
    routes.extend(runs.routes(page, caller_of, posted, page.clock))
    routes.extend(fleetwide.routes(page, caller_of, posted, page.clock))
    routes.extend(operations.routes(page, caller_of, posted))
    routes.extend(search.routes(page, caller_of, page.clock))
    routes.extend(inbox.routes(page, caller_of, page.clock))
    app = Starlette(routes=routes, max_body_size=BODY_MOST)
    app.state.templates = Jinja2Templates(env=environment())
    app.state.page = page
    joining = None if page.joins is None or page.passkeys is None else page.joins.joining
    inner = app if page.passkeys is None else ceremony.Gated(app, page.passkeys, joining)

    async def guarded(why: str, node: str | None) -> None:
        caller = api.Caller(frozenset(), None, Role.SERVICE)
        try:
            await page.act(caller, guard.GUARDED, why, None if node is None else f"node:{node}")
        except Exception as error:
            if page.fault is not None:
                page.fault(guard.GUARDED, error)

    return guard.Guard(inner, page.name, page.whois, page.admission.node, guarded, joining=joining)
