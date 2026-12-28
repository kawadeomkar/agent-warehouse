"""The screens of a new VM and of the runs, /new, /runs and /runs/<id>: the deploy form, held by the deploy operation's
own validate_only and answered 303 to its run's screen; the jobs the session's caller may follow, as logs lists them;
and one run, which the page's script draws from its stream, with the sign-in attempts its create started
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import json
import secrets
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.client import status as told
from claude_vm.control.service import api, approvals, jobs, listing
from claude_vm.control.service.page import screens
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import VERBS, Line
from claude_vm.text import one_line

if TYPE_CHECKING:
    import sqlite3

    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page
    from claude_vm.control.service.page.shell import Nav

LOGS: Final = listing.LOGS
DEPLOY: Final = names.DEPLOY
FORM: Final = "application/x-www-form-urlencoded"
FIELDS: Final = ("name", "host", "cores", "memory", "disk", "repos")
SIZES: Final = ("cores", "memory", "disk", "repos")
TAKEN: Final = (*FIELDS, "signin", "request_id")
ON: Final = "on"
SIGNIN: Final = "signin"
FIELD_OF: Final = {
    "names": "name",
    "host": "host",
    "cores": "cores",
    "memory": "memory",
    "disk": "disk",
    "repos": "repos",
}
HINTS: Final = {
    "name": "Letters, digits, dots, underscores and hyphens, starting with a letter or a digit. Empty: the fleet's"
    " default VM.",
    "host": "The Proxmox host it is made on.",
    "cores": "Empty: the host's vm_cores setting.",
    "memory": "MiB, or a number with G. Empty: the host's vm_memory_mb setting.",
    "disk": "A number with G or T. Empty: the host's vm_disk_size setting.",
    "repos": "Comma-separated. Empty: the github_projects setting.",
}
UNNAMED: Final = (
    "Name the VM to sign in to: a create with no name makes the fleet's default VM, with no sign-in after it."
)
OWN: Final = frozenset({"request.reused", approvals.THEN_DIFFERS})
ANEW: Final = "This form was sent before as it stood then: Create sends it as it is now, as a new request."
LOCK: Final = "lock.held"
WAITING: Final = "The create waits for a person's approval, on its own page: approve it there and it starts."
HOSTS: Final = {
    f"{DEPLOY}.host_unknown": "No host of the fleet's has that name.",
    f"{DEPLOY}.unhosted": "The fleet has several hosts: choose one.",
}
HELD: Final = "Job {holder} ({kind}) holds {resource}: the create is refused until that job ends."
UNREAD_HOSTS: Final = "The controller did not say its hosts: {said}"
UNOPENED: Final = "its fleet is not opened yet"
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
    names.CANCEL_SIGNIN: "Cancel Claude's sign-in",
    names.START_TAILSCALE: "Sign in to Tailscale",
    names.CHECK_TAILSCALE: "Check Tailscale's sign-in",
    names.READ_STATUS: "Read status",
}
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
    approval: str = ""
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


def path(job: object) -> str:
    """The page's path of a run's screen, /runs/<id>, the ID held to a job's pattern; refused with ValueError
    otherwise."""
    if not isinstance(job, str) or not patterns.full("job_id", job):
        raise ValueError("a run's screen is named by a job's ID")
    return f"/runs/{job}"


def approval_path(approval: object) -> str:
    """The page's path of an approval's own page, /approvals/<id>, the ID held to an approval's; refused with
    ValueError otherwise."""
    if not isinstance(approval, str) or approvals._ID.fullmatch(approval) is None:
        raise ValueError("an approval's page is named by an approval's ID")
    return f"{approvals.PAGE}{approval}"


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
    for a value; a lock held, as validate_only lists it or the admission refuses it, in HELD's words; else the answer's
    message; and an approval waited for in WAITING's words, its page drawn from waits(answer)."""
    error = answer.get("error")
    if isinstance(error, Mapping):
        data = error.get("data")
        code = str(data.get("code")) if isinstance(data, Mapping) else ""
        if code == LOCK and isinstance(data, Mapping):
            return {}, [_held(data)]
        if code == approvals.REQUIRED:
            return {}, [WAITING]
        if code in OWN:
            return {}, [ANEW]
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
    return {}, [_held(one) for one in (held if isinstance(held, list) else []) if isinstance(one, Mapping)]


def _held(one: Mapping[str, object]) -> str:
    return HELD.format(**{key: one_line(one.get(key), TEXT_MOST) for key in ("holder", "kind", "resource")})


def _code(answer: Mapping[str, object]) -> str:
    error = answer.get("error")
    data = error.get("data") if isinstance(error, Mapping) else None
    return str(data.get("code")) if isinstance(data, Mapping) else ""


def waits(answer: Mapping[str, object]) -> str:
    """The approval a refused create waits for, by the ID the API names; "" where it waits for none."""
    error = answer.get("error")
    data = error.get("data") if isinstance(error, Mapping) else None
    if not isinstance(data, Mapping) or data.get("code") != approvals.REQUIRED:
        return ""
    approval = data.get(approvals.APPROVAL)
    return approval if isinstance(approval, str) and approvals._ID.fullmatch(approval) else ""


def _pattern(field_name: str) -> str:
    for option in VERBS[DEPLOY].options:
        if option.field == field_name and option.pattern is not None:
            return option.pattern
    return ""


def _run(one: Mapping[str, object], now: float) -> Run:
    ident, state = one_line(one.get("id"), 64), one_line(one.get("state"), 32)
    kind = one_line(one.get("kind"), 64)
    started = one.get("started")
    words, pill = STATES.get(state, (state.capitalize() or "Not said", "warn"))
    return Run(
        id=ident,
        linked=patterns.full("job_id", ident),
        title=KINDS.get(kind, kind),
        command=one_line(one.get("command"), TEXT_MOST) if kind in VERBS else "",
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
    return [_run(one, now) for one in found[: listing.LISTED_MOST] if isinstance(one, Mapping)], ""


def _said(verb: str, value: str, host: str = "", **extra: object) -> str:
    words = VERBS[verb].words
    if words is None or words.pattern is None or not patterns.full(words.pattern, value):
        return ""
    try:
        return printer.as_aw(Line(verb, {words.field: [value] if words.plural else value, **extra}, host))
    except ValueError:
        return ""


def minutes(seconds: int) -> str:
    """seconds as the sign-in card says it: whole minutes where it is some, else seconds."""
    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds // 60} minute{'s' if seconds != 60 else ''}"
    return f"{seconds} second{'s' if seconds != 1 else ''}"


def attempt(shown: Mapping[str, object], now: float, host: str | None = "") -> dict[str, object]:
    """An attempt as the run's screen draws it: its ID, machine, state and claude's words, its link only where it is
    the page claude printed and holds whole, the seconds its link still works, whether a start is offered again, and
    the machine's login and code lines, host their --host where one is given (a fleet of several), none where None."""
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
        "login": "" if host is None else _said("login", machine, host, only="claude"),
        "code": "" if host is None else _said("code", machine, host),
    }


def routes(page: Page, caller_of: Caller, posted: Posted, clock: Callable[[], float]) -> list[Route]:
    """The screens' routes, each served only to a session's caller: every act through the API's dispatch as that
    caller, and a POST only as the page takes one (posted)."""
    from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page.app import render

    def refused(status: int) -> Response:
        return PlainTextResponse("Not admitted.\n" if status in (401, 403) else "Refused.\n", status)

    async def shown(request: Request, name: str, code: int = 200, *, active: Nav, **said: object) -> Response:
        return await render(request, name, {"ceremony": "", **said}, active=active, code=code)

    async def hosts() -> tuple[tuple[str, ...], list[str]]:
        """The hosts a deploy takes, from the fleet the deploy's ask reads (page.hosts, verbs.operation's hosts), never
        the status read's report, whose hosts hold the listed machines' section (card L37)."""
        found = None if page.hosts is None else await page.hosts()
        if found is None:
            return (), [UNREAD_HOSTS.format(said=UNOPENED)]
        return tuple(sorted(str(host) for host in found if patterns.full("current_host", str(host)))), []

    def drawn(given: Mapping[str, str], answer: Mapping[str, object]) -> Form:
        values = {name: one_line(given.get(name, ""), TEXT_MOST) for name in FIELDS}
        fields, said = refusals(answer)
        signin = given.get(SIGNIN) == ON
        return Form(values, (), fields, tuple(said), line(arguments(given)), signin=signin, approval=waits(answer))

    async def new(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        found, said = await hosts()
        values = dict.fromkeys(FIELDS, "") | {"host": found[0] if found else ""}
        made = arguments(values | {SIGNIN: ON})
        form = Form(values, found, said=tuple(said), line=line(made), request=secrets.token_hex(16))
        return await shown(request, "new.html", active="new", title="New VM", form=form)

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
        caller, given = got
        params = {**arguments(given), jobs.VALIDATE_ONLY: True}
        form = drawn(given, await page.api.dispatch(api.Request(DEPLOY, params), caller))
        return JSONResponse({"line": form.line, "refused": dict(form.refused), "said": list(form.said)})

    async def create(request: Request) -> Response:
        got = await form_of(request)
        if not isinstance(got, tuple):
            return got
        caller, given = got
        request_id = given.get("request_id", "")
        params = {**arguments(given), jobs.REQUEST_ID: request_id}
        answer = await page.api.dispatch(api.Request(DEPLOY, params), caller)
        result = answer.get("result")
        job = result.get("id") if isinstance(result, Mapping) else None
        if isinstance(job, str) and patterns.full("job_id", job):
            return RedirectResponse(path(job), 303)
        form = drawn(given, answer if "error" in answer else {"error": {"message": WAITS.format(said="no job")}})
        found, unread = await hosts()
        again = Form(
            form.values,
            found,
            form.refused,
            (*form.said, *unread),
            form.line,
            request_id if api._ID.fullmatch(request_id) and _code(answer) not in OWN else secrets.token_hex(16),
            form.signin,
            opened=bool(set(form.refused) & set(SIZES)),
            approval=form.approval,
        )
        return await shown(request, "new.html", 400, active="new", title="New VM", form=again)

    async def every(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        found, said = listed(await page.api.dispatch(api.Request(LOGS, {}), caller), clock())
        return await shown(request, "runs.html", active="runs", title="Runs", runs=found, said=said, logs=_said_logs())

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
        answer = await page.api.dispatch(api.Request(LOGS, {listing.JOB: job}), caller)
        result = answer.get("result")
        one = {**result, "state": state} if isinstance(result, Mapping) else {"id": job, "state": state}
        run = _run({**one, "kind": one.get("kind", ""), "command": ""}, clock())
        title = run.title or "Run"
        run = Run(job, True, title, "", "", run.ago, state, run.words, run.pill, run.open)
        lines = {verb: _said(verb, job) for verb in ("cancel", LOGS)}
        follow = _said(LOGS, job, follow=True)
        methods = {"cancel": jobs.CANCEL, "start": names.START_SIGNIN, "complete": names.COMPLETE_SIGNIN}
        said = {"title": run.title, "run": run, "lines": lines, "follow": follow, "methods": methods}
        return await shown(request, "run.html", active="runs", **said)

    async def attempts(request: Request) -> Response:
        job = request.path_params["ident"]
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        if not patterns.full("job_id", job) or await page.jobs.followable(job, caller) is not None:
            return PlainTextResponse("Not found.\n", 404)
        now = clock()
        found: list[dict[str, object]] = [] if page.signins is None else await page.signins.of_job(job)
        found += [] if page.signins is None else page.signins.chained(job)
        seconds = 0 if page.code_seconds is None else await page.code_seconds()
        host = await page.jobs.store.read(lambda connection: _hosted(job, connection)) if found else None
        if found and host is None:
            host = await located(caller, {str(each.get("machine")) for each in found})
        said = [attempt(each, now, (host or {}).get(str(each.get("machine")))) for each in found]
        return JSONResponse({"attempts": said, "paste": minutes(seconds) if seconds > 0 else ""})

    async def located(caller: api.Caller, machines: set[str]) -> dict[str, str]:
        fleet = None if page.hosts is None else await page.hosts()
        if fleet is not None and len(fleet) < 2:
            return dict.fromkeys(machines, "")
        answer = await page.api.dispatch(api.Request(screens.STATUS, {}), caller)
        result = answer.get("result")
        hosts = result.get("hosts") if isinstance(result, Mapping) else None
        if not isinstance(hosts, Mapping):
            return {}
        found: dict[str, list[str]] = {}
        for host, read in hosts.items():
            report = read.get("report") if isinstance(read, Mapping) else None
            vms = report.get("vms") if isinstance(report, Mapping) else None
            for vm in vms if isinstance(vms, list) else []:
                name = vm.get("name") if isinstance(vm, Mapping) else None
                if name in machines and patterns.full("current_host", str(host)) and (fleet is None or host in fleet):
                    found.setdefault(str(name), []).append(str(host))
        return {name: where[0] for name, where in found.items() if len(where) == 1}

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


def _hosted(job: str, connection: sqlite3.Connection) -> dict[str, str] | None:
    from claude_vm.control.job import verbs
    from claude_vm.control.service import signins

    row = connection.execute("SELECT kind, request_id, arguments FROM jobs WHERE id = ?", (job,)).fetchone()
    if row is not None and row[0] == signins.START and str(row[1]).startswith(f"{signins.SIGNIN}:"):
        created = str(row[1]).split(":")[1]
        row = connection.execute("SELECT kind, request_id, arguments FROM jobs WHERE id = ?", (created,)).fetchone()
    given = json.loads(row[2]) if row is not None else None
    if not isinstance(given, dict) or not isinstance(given.get(verbs.HOSTED), str):
        return None
    named = given.get("names")
    host = str(given[verbs.HOSTED]) if given.get(verbs.MANY) is True else ""
    return {str(name): host for name in named} if isinstance(named, list) else {}
