"""The screens of a new VM and of the runs, /new, /runs and /runs/<id>: the deploy form, held by the deploy operation's
own validate_only and answered 303 to its run's screen; the jobs the session's caller may follow, as logs lists them;
and one run, which the page's script draws from its stream, with the sign-in attempts its create started
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import secrets
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.client import status as told
from claude_vm.control.service import api, jobs
from claude_vm.control.service.page import screens
from claude_vm.fleet import registry
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import VERBS, Line
from claude_vm.text import one_line

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page

LOGS: Final = "logs"
DEPLOY: Final = names.DEPLOY
CODE_SECONDS: Final = "claude_signin_code_seconds"
FORM: Final = "application/x-www-form-urlencoded"
FIELDS: Final = ("name", "host", "cores", "memory", "disk", "repos")
SIZES: Final = ("cores", "memory", "disk", "repos")
TAKEN: Final = (*FIELDS, "signin", "request_id")
ON: Final = "on"
SIGNIN: Final = "signin"
PATTERN: Final = {"name": "vm_name", "host": "current_host", "cores": "cores", "memory": "memory", "disk": "disk"}
FIELD_OF: Final = {
    "names": "name",
    "host": "host",
    "cores": "cores",
    "memory": "memory",
    "disk": "disk",
    "repos": "repos",
}
HINTS: Final = {
    "name": "Letters, digits, dots, underscores and hyphens, starting with a letter or a digit.",
    "host": "The Proxmox host it is made on.",
    "cores": "Empty: the host's vm_cores setting.",
    "memory": "MiB, or a number with G. Empty: the host's vm_memory_mb setting.",
    "disk": "A number with G or T. Empty: the host's vm_disk_size setting.",
    "repos": "Comma-separated. Empty: the github_projects setting.",
}
UNNAMED: Final = "Name the VM to create."
HOSTS: Final = {
    f"{DEPLOY}.host_unknown": "No host of the fleet's has that name.",
    f"{DEPLOY}.unhosted": "The fleet has several hosts: choose one.",
}
HELD: Final = "Job {holder} ({kind}) holds {resource}: the create is refused until that job ends."
UNREAD_HOSTS: Final = "The controller did not say its hosts: {said}"
UNLISTED: Final = "The controller did not answer its list of runs: {said}"
WAITS: Final = "The create was not started: {said}"
OPEN_STATES: Final = frozenset({"admitted", "running"})
STATES: Final = {
    "admitted": ("Running", "busy"),
    "running": ("Running", "busy"),
    "cancelling": ("Stopping", "warn"),
    "succeeded": ("Done", "ok"),
    "failed": ("Failed", "bad"),
    "cancelled": ("Cancelled", ""),
    "declined": ("Declined", ""),
    "lost": ("Lost", "bad"),
}
KINDS: Final = {
    DEPLOY: "Create or configure",
    names.DESTROY: "Delete",
    names.START_SIGNIN: "Sign in to Claude",
    names.COMPLETE_SIGNIN: "Send Claude's code",
    names.READ_STATUS: "Read status",
}
LISTED_MOST: Final = 200
TEXT_MOST: Final = 400

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Posted = Callable[["Request", str], int | None]


@dataclass(frozen=True)
class Form:
    """The deploy form as drawn: each field's text, the hosts to choose from, each refused field's words, what is said
    of the whole, the command it makes, its request's ID, whether a sign-in follows and whether the more is open."""

    values: Mapping[str, str]
    hosts: tuple[str, ...]
    refused: Mapping[str, str] = field(default_factory=dict[str, str])
    said: tuple[str, ...] = ()
    line: str = ""
    request: str = ""
    signin: bool = True
    opened: bool = False
    hints: Mapping[str, str] = field(default_factory=lambda: dict(HINTS))


@dataclass(frozen=True)
class Run:
    """A run as listed or drawn: its ID, whether it has a screen, its kind's words, its command, the device that asked,
    when it began, its state, its state's words and pill, and whether it may still be cancelled."""

    id: str
    linked: bool
    title: str
    command: str
    device: str
    ago: str
    state: str
    words: str
    pill: str
    open: bool


async def code_seconds() -> int:
    """claude_signin_code_seconds at its default, where no fleet is read."""
    seconds = registry.row(CODE_SECONDS).default
    return seconds if isinstance(seconds, int) else 0


def path(job: object) -> str:
    """The page's path of a run's screen, /runs/<id>, the ID held to a job's pattern; refused with ValueError
    otherwise."""
    if not isinstance(job, str) or not patterns.full("job_id", job):
        raise ValueError("a run's screen is named by a job's ID")
    return f"/runs/{job}"


def taken(body: bytes) -> dict[str, str] | None:
    """The deploy form's fields of a body, each of TAKEN at most once and no other; None otherwise."""
    try:
        pairs = urllib.parse.parse_qsl(
            body.decode("ascii"), keep_blank_values=True, strict_parsing=bool(body), max_num_fields=len(TAKEN)
        )
    except (UnicodeDecodeError, ValueError):
        return None
    given = dict(pairs)
    return given if len(pairs) == len(given) and set(given) <= set(TAKEN) else None


def arguments(given: Mapping[str, str]) -> dict[str, object]:
    """The deploy operation's arguments of the form's fields: the name the one VM, the rest each where it is not empty,
    and then: signin where the box is ticked."""
    text = {name: given.get(name, "").strip() for name in FIELDS}
    made: dict[str, object] = {"names": [text["name"]]} if text["name"] else {}
    made |= {name: text[name] for name in ("host", *SIZES) if text[name]}
    return made | ({jobs.THEN: SIGNIN} if given.get(SIGNIN) == ON else {})


def line(made: Mapping[str, object]) -> str:
    """The command the form makes, as the printer writes it, the host as its flag; "" where it writes none."""
    host = made.get("host")
    values = {name: value for name, value in made.items() if name not in ("host", jobs.THEN)}
    try:
        return printer.as_aw(Line(DEPLOY, values, host if isinstance(host, str) else ""))
    except ValueError:
        return ""


def refusals(answer: Mapping[str, object]) -> tuple[dict[str, str], list[str]]:
    """What an answer of the deploy operation refuses: by the form's field where it names one, the pattern's own words
    for a value, else the answer's message; and validate_only's lock refusals, each as said."""
    error = answer.get("error")
    if isinstance(error, Mapping):
        data = error.get("data")
        code = str(data.get("code")) if isinstance(data, Mapping) else ""
        if code in HOSTS:
            return {"host": HOSTS[code]}, []
        if code == f"{DEPLOY}.{jobs.THEN}:value":
            return {"name": UNNAMED}, []
        named = code.removeprefix(f"{DEPLOY}.").partition(":")[0]
        if code.startswith(f"{DEPLOY}.") and named in FIELD_OF:
            words = VERBS[DEPLOY].words if named == "names" else None
            pattern = words.pattern if words is not None else _pattern(named)
            said = patterns.PATTERNS[pattern].words if pattern in patterns.PATTERNS else one_line(error.get("message"))
            return {FIELD_OF[named]: f"Not {said}."}, []
        return {}, [one_line(error.get("message"), TEXT_MOST) or "The controller refused it."]
    result = answer.get("result")
    held = result.get("refusals") if isinstance(result, Mapping) else None
    said = [
        HELD.format(**{key: one_line(one.get(key), TEXT_MOST) for key in ("holder", "kind", "resource")})
        for one in (held if isinstance(held, list) else [])
        if isinstance(one, Mapping)
    ]
    return {}, said


def _pattern(field_name: str) -> str:
    for option in VERBS[DEPLOY].options:
        if option.field == field_name and option.pattern is not None:
            return option.pattern
    return ""


def _hosts(answer: Mapping[str, object]) -> tuple[str, ...]:
    result = answer.get("result")
    hosts = result.get("hosts") if isinstance(result, Mapping) else None
    return tuple(sorted(str(host) for host in hosts if patterns.full("current_host", str(host)))) if hosts else ()


def _run(one: Mapping[str, object], now: float) -> Run:
    ident, state = one_line(one.get("id"), 64), one_line(one.get("state"), 32)
    kind = one_line(one.get("kind"), 64)
    started = one.get("started")
    words, pill = STATES.get(state, (state.capitalize() or "Not said", "warn"))
    return Run(
        id=ident,
        linked=patterns.full("job_id", ident),
        title=KINDS.get(kind, kind),
        command=one_line(one.get("command"), TEXT_MOST),
        device=one_line(one.get("device"), 64),
        ago=told.ago(now - started) if isinstance(started, (int, float)) and told.number(started) else "",
        state=state,
        words=words,
        pill=pill,
        open=state in OPEN_STATES,
    )


def listed(answer: Mapping[str, object], now: float) -> tuple[list[Run], str]:
    """The runs logs answered, newest first as it lists them, and what is said where it answered none."""
    result = answer.get("result")
    found = result.get("jobs") if isinstance(result, Mapping) else None
    if not isinstance(found, list):
        error = answer.get("error")
        message = error.get("message") if isinstance(error, Mapping) else None
        return [], UNLISTED.format(said=one_line(message, TEXT_MOST) or "no answer")
    return [_run(one, now) for one in found[:LISTED_MOST] if isinstance(one, Mapping)], ""


def _said(verb: str, value: str, **extra: object) -> str:
    words = VERBS[verb].words
    if words is None or words.pattern is None or not patterns.full(words.pattern, value):
        return ""
    try:
        return printer.as_aw(Line(verb, {words.field: [value] if words.plural else value, **extra}, ""))
    except ValueError:
        return ""


def minutes(seconds: int) -> str:
    """seconds as the sign-in card says it: whole minutes where it is some, else seconds."""
    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds // 60} minute{'s' if seconds != 60 else ''}"
    return f"{seconds} second{'s' if seconds != 1 else ''}"


def attempt(shown: Mapping[str, object], now: float) -> dict[str, object]:
    """An attempt as the run's screen draws it: its ID, machine, state and claude's words, its link only where it is
    the page claude printed and holds whole, the seconds its link still works, whether a start is offered again, and
    the machine's login and code lines."""
    from claude_vm.control.service import signins

    page, expires = shown.get("page"), shown.get("expires_at")
    machine = one_line(shown.get("machine"), 255)
    trusted = isinstance(page, str) and page != "" and signins._page(page)
    left = max(0, int(expires - now)) if isinstance(expires, (int, float)) and told.number(expires) else None
    return {
        "attempt": one_line(shown.get("attempt"), 64),
        "machine": machine,
        "state": one_line(shown.get("state"), 32),
        "page": page if trusted else "",
        "left": left,
        "said": one_line(shown.get("said"), signins.SAID_MOST),
        "offered": shown.get("offered") == signins.START,
        "login": _said("login", machine, only="claude"),
        "code": _said("code", machine),
    }


def routes(page: Page, caller_of: Caller, posted: Posted, clock: Callable[[], float]) -> list[Route]:
    """The screens' routes, each served only to a session's caller: every act through the API's dispatch as that
    caller, and a POST only as the page takes one (posted)."""
    from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    def refused(status: int) -> Response:
        return PlainTextResponse("Not admitted.\n" if status in (401, 403) else "Refused.\n", status)

    def shown(request: Request, name: str, code: int = 200, **said: object) -> Response:
        context = {"ceremony": "", **said}
        return request.app.state.templates.TemplateResponse(request, name, context, status_code=code)

    async def hosts(caller: api.Caller) -> tuple[tuple[str, ...], list[str]]:
        answer = await page.api.dispatch(api.Request(screens.STATUS, {}), caller)
        if "result" in answer:
            return _hosts(answer), []
        error = answer.get("error")
        message = error.get("message") if isinstance(error, Mapping) else None
        return (), [UNREAD_HOSTS.format(said=one_line(message, TEXT_MOST) or "no answer")]

    async def checked(caller: api.Caller, given: Mapping[str, str]) -> tuple[dict[str, object], Form]:
        made = arguments(given)
        values = {name: one_line(given.get(name, ""), TEXT_MOST) for name in FIELDS}
        form = Form(values, (), line=line(made), signin=given.get(SIGNIN) == ON)
        if not values["name"]:
            return made, Form(values, (), {"name": UNNAMED}, line=form.line, signin=form.signin)
        params = {**made, jobs.VALIDATE_ONLY: True}
        refused_fields, said = refusals(await page.api.dispatch(api.Request(DEPLOY, params), caller))
        return made, Form(values, (), refused_fields, tuple(said), form.line, signin=form.signin)

    async def new(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        found, said = await hosts(caller)
        values = dict.fromkeys(FIELDS, "") | {"host": found[0] if found else ""}
        made = arguments(values | {SIGNIN: ON})
        form = Form(values, found, said=tuple(said), line=line(made), request=secrets.token_hex(16))
        return shown(request, "new.html", title="New VM", form=form)

    async def form_of(request: Request) -> tuple[api.Caller, dict[str, str]] | Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        given = taken(await request.body())
        return refused(400) if given is None else (caller, given)

    async def check(request: Request) -> Response:
        got = await form_of(request)
        if not isinstance(got, tuple):
            return got
        _, form = await checked(*got)
        return JSONResponse({"line": form.line, "refused": dict(form.refused), "said": list(form.said)})

    async def create(request: Request) -> Response:
        got = await form_of(request)
        if not isinstance(got, tuple):
            return got
        caller, given = got
        made, form = await checked(caller, given)
        request_id = given.get("request_id", "")
        if not form.refused and not form.said:
            params = {**made, jobs.REQUEST_ID: request_id}
            answer = await page.api.dispatch(api.Request(DEPLOY, params), caller)
            result = answer.get("result")
            job = result.get("id") if isinstance(result, Mapping) else None
            if isinstance(job, str) and patterns.full("job_id", job):
                return RedirectResponse(path(job), 303)
            fields, said = refusals(answer) if "error" in answer else ({}, [WAITS.format(said="no job was named")])
            form = Form(form.values, (), fields, tuple(said), form.line, signin=form.signin)
        found, unread = await hosts(caller)
        again = Form(
            form.values,
            found,
            form.refused,
            (*form.said, *unread),
            form.line,
            request_id if api._ID.fullmatch(request_id) else secrets.token_hex(16),
            form.signin,
            opened=bool(set(form.refused) & set(SIZES)),
        )
        return shown(request, "new.html", 400, title="New VM", form=again)

    async def every(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        found, said = listed(await page.api.dispatch(api.Request(LOGS, {}), caller), clock())
        return shown(request, "runs.html", title="Runs", runs=found, said=said, logs=_said_logs())

    async def one(request: Request) -> Response:
        job = request.path_params["ident"]
        if not patterns.full("job_id", job):
            return PlainTextResponse("Not found.\n", 404)
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        if await page.jobs.followable(job, caller) is not None:
            return PlainTextResponse("Not found.\n", 404)
        state = await page.jobs.state(job) or ""
        found, _ = listed(await page.api.dispatch(api.Request(LOGS, {}), caller), clock())
        mine = [run for run in found if run.id == job]
        words, pill = STATES.get(state, (state.capitalize(), "warn"))
        run = mine[0] if mine else Run(job, True, "Run", "", "", "", state, words, pill, state in OPEN_STATES)
        run = Run(run.id, True, run.title, run.command, run.device, run.ago, state, words, pill, state in OPEN_STATES)
        lines = {verb: _said(verb, job) for verb in ("cancel", LOGS)}
        follow = _said(LOGS, job, follow=True)
        methods = {"cancel": jobs.CANCEL, "start": names.START_SIGNIN, "complete": names.COMPLETE_SIGNIN}
        return shown(request, "run.html", title=run.title, run=run, lines=lines, follow=follow, methods=methods)

    async def attempts(request: Request) -> Response:
        job = request.path_params["ident"]
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        if not patterns.full("job_id", job) or await page.jobs.followable(job, caller) is not None:
            return PlainTextResponse("Not found.\n", 404)
        now = clock()
        found: list[dict[str, object]] = [] if page.signins is None else await page.signins.of_job(job)
        seconds = await page.code_seconds()
        said = [attempt(each, now) for each in found]
        return JSONResponse({"attempts": said, "paste": minutes(seconds) if seconds > 0 else ""})

    return [
        Route("/new", new, methods=["GET"]),
        Route("/new", create, methods=["POST"]),
        Route("/new/check", check, methods=["POST"]),
        Route("/runs", every, methods=["GET"]),
        Route("/runs/{ident}", one, methods=["GET"]),
        Route("/runs/{ident}/signins", attempts, methods=["GET"]),
    ]


def _said_logs() -> str:
    return printer.as_aw(Line(LOGS, {}, ""))
