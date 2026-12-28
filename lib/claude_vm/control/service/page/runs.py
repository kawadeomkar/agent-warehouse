"""The screens of a new VM and of the runs, /new, /runs and /runs/<id>: the deploy form, held by the deploy operation's
own validate_only and answered 303 to its run's screen; the jobs the session's caller may follow, as logs lists them,
kept by a view's filter; and one run, its steps drawn from logs' first page of its events and again by the page's
script from its stream, by one rule, with the sign-in attempts its create started and a Ready card at a good end
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import functools
import json
import math
import re
import secrets
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.client import status as told
from claude_vm.control.job import verbs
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
ALL: Final = "all"
# §16.11
SHOWS: Final = {ALL: "All", "running": "Running", "failed": "Failed", "mine": "Mine"}
MOVING: Final = OPEN_STATES | {jobs.CANCELLING}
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
DECLARED: Final = "run.declared"
STAGE: Final = "stage"
ENDED: Final = frozenset({"done", "bad", "skip"})
# test: tests/unit/test_control_runs.py::test_a_step_s_time_is_its_events_and_a_run_cancelled_unstarted_says_so
LONGEST: Final = 10**9

METHODS: Final = {"cancel": jobs.CANCEL, "start": names.START_SIGNIN, "complete": names.COMPLETE_SIGNIN}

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
    """A run as listed or drawn: its ID, whether it has a screen, its kind's words and the machines it names, its
    command, the device that asked, when it began, its state, its state's words and pill, whether it may still be
    cancelled, and a verb's host and machines as logs says them (none for another kind)."""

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
    host: str = ""
    machines: tuple[str, ...] = ()


@dataclass(frozen=True)
class Step:
    """A stage of a run as its steps draw it: its key and label, as run.declared lists it; its mark, todo, now, done,
    bad or skip, as its stage events say; and the whole seconds it took, None while it runs or where a time is not
    a finite number, so that no wrong time is drawn."""

    key: str
    label: str
    mark: str
    seconds: int | None

    @property
    def lasted(self) -> str:
        """The seconds as a time element's datetime says a duration: PT<n>S."""
        return f"PT{self.seconds}S"

    @property
    def took(self) -> str:
        """The seconds as the steps say them: 38 s, 1 min 44 s, 2 h 5 min."""
        return lasting(self.seconds or 0)


@dataclass(frozen=True)
class Ready:
    """A machine a run made or signed in, as its Ready card draws it: its name, the aw code line that opens it, the host
    its page is on ("" where not known), and whether the card shows now: the run succeeded, and the machine's sign-in,
    where it has one, is signed in."""

    machine: str
    code: str
    host: str
    shown: bool


@dataclass
class _Staged:
    label: str
    mark: str = "todo"
    started: bool = False
    start: float | None = None
    end: float | None = None


def path(job: object) -> str:
    """The page's path of a run's screen, /runs/<id>, the ID held to a job's pattern; refused with ValueError
    otherwise."""
    if not isinstance(job, str) or not patterns.full("job_id", job):
        raise ValueError("a run's screen is named by a job's ID")
    return f"/runs/{job}"


def runs_path(show: object, host: object) -> str:
    """The page's path of the Runs list kept by show, one of SHOWS (ALL: none), of one host's runs where host is one
    ("" for every host's), held to current_host's pattern; refused with ValueError otherwise."""
    if not isinstance(show, str) or show not in SHOWS or not isinstance(host, str):
        raise ValueError("the runs are kept by one of the list's filters")
    if host and not patterns.full("current_host", host):
        raise ValueError("the runs are kept by a host's name")
    query = {"show": show} if show != ALL else {}
    query |= {"host": host} if host else {}
    return f"/runs?{urllib.parse.urlencode(query)}" if query else "/runs"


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
    host, named = one.get(listing.HOST), one.get("machines")
    verb = kind in VERBS
    listed = named if verb and isinstance(named, list) else []
    machines = tuple(name for name in listed if isinstance(name, str) and patterns.full("vm_name", name))
    title = KINDS.get(kind, kind)
    return Run(
        id=ident,
        linked=patterns.full("job_id", ident),
        title=f"{title} {', '.join(machines)}" if machines else title,
        command=one_line(one.get("command"), TEXT_MOST) if verb else "",
        device=one_line(one.get("device"), 64),
        ago=told.ago(now - started) if isinstance(started, (int, float)) and told.number(started) else "",
        state=state,
        words=words,
        pill=pill,
        open=state in OPEN_STATES,
        host=host if verb and isinstance(host, str) and patterns.full("current_host", host) else "",
        machines=machines,
    )


def kept(found: Sequence[Run], show: str, device: str | None) -> list[Run]:
    """The runs of found show keeps, a view of what logs answered as the caller that widens nothing: running ones
    (admitted, running or cancelling), failed ones, those device asked for (mine), or all for any other show."""
    if show == "running":
        return [run for run in found if run.state in MOVING]
    if show == "failed":
        return [run for run in found if run.state == "failed"]
    if show == "mine":
        return [run for run in found if device is not None and run.device == device]
    return list(found)


def lasting(seconds: int) -> str:
    """seconds as a step's time says them: under a minute in seconds, under an hour in minutes and seconds, else in
    hours and minutes."""
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min" + (f" {seconds % 60} s" if seconds % 60 else "")
    return f"{seconds // 3600} h" + (f" {seconds // 60 % 60} min" if seconds // 60 % 60 else "")


def _at(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        at = float(value)
    except OverflowError:
        return None
    return at if math.isfinite(at) else None


def steps(events: Sequence[object]) -> tuple[Step, ...] | None:
    """The stages the last run.declared of events lists, each marked by the stage events after it as runs.js marks
    them, with its seconds: its outcome's time less the time of its first event with no outcome, rounded half up, both
    finite and in order, at most LONGEST; None where no event declares the run. runs.js draws its stream by the same
    rule."""
    stages: dict[str, _Staged] | None = None
    for each in events:
        event = each if isinstance(each, Mapping) else {}
        given = event.get("data")
        data = given if isinstance(given, Mapping) else {}
        if event.get("kind") == DECLARED:
            listed = data.get("stages")
            stages = {}
            for stage in listed if isinstance(listed, list) else []:
                key = stage.get("key") if isinstance(stage, Mapping) else None
                if isinstance(stage, Mapping) and isinstance(key, str) and key not in stages:
                    label = stage.get("label")
                    stages[key] = _Staged(one_line(label if isinstance(label, str) else key, TEXT_MOST))
            continue
        text = event.get("text")
        staged = None if event.get("kind") != STAGE or stages is None or not isinstance(text, str) else stages.get(text)
        if staged is None:
            continue
        said = data.get("outcome")
        outcome = said if isinstance(said, str) else ""
        if not outcome:
            staged.mark = "now"
            if not staged.started:
                staged.started, staged.start = True, _at(event.get("time"))
        else:
            staged.mark = "bad" if outcome == "failed" else "skip" if outcome == "skipped" else "done"
            staged.end = _at(event.get("time"))
    if stages is None:
        return None
    return tuple(Step(key, staged.label, staged.mark, _seconds(staged)) for key, staged in stages.items())


def _seconds(staged: _Staged) -> int | None:
    start, end = staged.start, staged.end
    if staged.mark not in ENDED or start is None or end is None or not 0 <= end - start <= LONGEST:
        return None
    return math.floor(end - start + 0.5)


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
    """An attempt as the run's screen draws it: its ID, machine, state and claude's words (none where the service's
    own, GONE, are held, but the state its job ended in), its link only where it is the page claude printed and holds
    whole, the seconds its link still works, whether a start is offered again, and the machine's login and code lines,
    host their --host where one is given (a fleet of several), none where None."""
    from claude_vm.control.service import signins

    page, expires = shown.get("page"), shown.get("expires_at")
    machine = one_line(shown.get("machine"), 255)
    said = one_line(shown.get("said"), signins.SAID_MOST)
    gone = re.fullmatch(re.escape(signins.GONE).replace(re.escape("{state}"), "([a-z_]+)"), said)
    trusted = isinstance(page, str) and page != "" and signins._page(page)
    left = max(0, int(expires - now)) if isinstance(expires, (int, float)) and told.number(expires) else None
    return {
        "attempt": one_line(shown.get("attempt"), 64),
        "machine": machine,
        "state": one_line(shown.get("state"), 32),
        "page": page if trusted else "",
        "left": left,
        "said": "" if gone else said,
        "ended": gone[1] if gone else "",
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
        show, host = request.query_params.get("show", ALL), request.query_params.get("host", "")
        show = show if show in SHOWS else ALL
        host = host if patterns.full("current_host", host) else ""
        answer = await page.api.dispatch(api.Request(LOGS, {listing.HOST: host} if host else {}), caller)
        found, said = listed(answer, clock())
        shown_runs = kept(found, show, caller.device)
        drawn = {
            "title": "Runs",
            "runs": [(run, _said(LOGS, run.id, follow=True), _said("cancel", run.id)) for run in shown_runs],
            "said": said,
            "logs": _said_logs(),
            "shows": SHOWS,
            "show": show,
            "scope": host,
            "most": listing.LISTED_MOST,
            "methods": METHODS,
            "blank": Run("", False, "", "", "", "", "", "", "", False),
        }
        return await shown(request, "runs.html", active="runs", **drawn)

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
        paged = one.get("events")
        events = [each.get("event") for each in paged if isinstance(each, Mapping)] if isinstance(paged, list) else []
        run = _run({**one, "kind": one.get("kind", ""), "command": ""}, clock())
        title = _title(events) or run.title or "Run"
        run = Run(job, True, title, "", "", run.ago, state, run.words, run.pill, run.open)
        drawn = steps(events)
        said = {
            "title": run.title,
            "run": run,
            "steps": drawn or (),
            "unstarted": state == jobs.CANCELLED and not events,
            "ready": await readied(job, str(one.get("kind", "")), state, caller),
            "lines": {verb: _said(verb, job) for verb in ("cancel", LOGS)},
            "follow": _said(LOGS, job, follow=True),
            "methods": METHODS,
        }
        return await shown(request, "run.html", active="runs", **said)

    async def readied(job: str, kind: str, state: str, caller: api.Caller) -> list[Ready]:
        """The machines a create or a sign-in names, each with its Ready card: shown once the run succeeded and the
        machine's sign-in, where it has one, is signed in; its line's host by the create's rule, as the sign-in
        card's."""
        if kind not in (DEPLOY, names.START_SIGNIN, names.COMPLETE_SIGNIN):
            return []
        found: list[dict[str, object]] = [] if page.signins is None else await page.signins.of_job(job)
        found += [] if page.signins is None else page.signins.chained(job)
        signed = {str(each.get("machine")): str(each.get("state")) for each in found}
        placed = await page.jobs.store.read(functools.partial(_placed, job))
        named = placed.names if placed is not None and kind == DEPLOY and not placed.checked else ()
        machines = [name for name in dict.fromkeys([*named, *signed]) if patterns.full("vm_name", name)]
        if not machines:
            return []
        if placed is not None:
            where, many = dict.fromkeys(machines, placed.host), placed.many
        else:
            fleet = None if page.hosts is None else await page.hosts()
            alone = fleet is not None and len(fleet) == 1
            where = dict.fromkeys(machines, str(fleet[0])) if fleet and alone else await located(caller, set(machines))
            many = not alone
        made: list[Ready] = []
        for name in machines:
            host = where.get(name, "")
            line = "" if many and not host else _said("code", name, host if many else "")
            good = state == "succeeded" and signed.get(name, "signed_in") == "signed_in"
            made.append(Ready(name, line, host if patterns.full("current_host", host) else "", good))
        return made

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


@dataclass(frozen=True)
class _Place:
    names: tuple[str, ...]
    hosted: str
    many: bool
    checked: bool

    @property
    def host(self) -> str:
        return self.hosted if self.hosted != verbs.ALONE and patterns.full("current_host", self.hosted) else ""


def _placed(job: str, connection: sqlite3.Connection) -> _Place | None:
    """Where job's create (its own arguments, or a chained sign-in's create's) placed its machines: their names, the
    host it named (HOSTED), whether the fleet has several (MANY) and whether it was a dry run; None where it names no
    host."""
    from claude_vm.control.service import signins

    row = connection.execute("SELECT kind, request_id, arguments FROM jobs WHERE id = ?", (job,)).fetchone()
    if row is not None and row[0] == signins.START and str(row[1]).startswith(f"{signins.SIGNIN}:"):
        created = str(row[1]).split(":")[1]
        row = connection.execute("SELECT kind, request_id, arguments FROM jobs WHERE id = ?", (created,)).fetchone()
    given = json.loads(row[2]) if row is not None else None
    if not isinstance(given, dict) or not isinstance(given.get(verbs.HOSTED), str):
        return None
    named = given.get("names")
    listed = tuple(str(name) for name in named) if isinstance(named, list) else ()
    return _Place(listed, str(given[verbs.HOSTED]), given.get(verbs.MANY) is True, given.get("check") is True)


def _hosted(job: str, connection: sqlite3.Connection) -> dict[str, str] | None:
    placed = _placed(job, connection)
    if placed is None:
        return None
    return {name: placed.hosted if placed.many else "" for name in placed.names}


def _title(events: Sequence[object]) -> str:
    """The title the last run.declared of events gives, as runs.js draws it; "" where none gives one."""
    title = ""
    for event in events:
        data = event.get("data") if isinstance(event, Mapping) and event.get("kind") == DECLARED else None
        said = data.get("title") if isinstance(data, Mapping) else None
        title = one_line(said, TEXT_MOST) if isinstance(said, str) and said else title
    return title
