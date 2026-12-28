"""All operations, /operations: every operation of a verb the page may ask, a form generated from its verb's JSON Schema
where no screen writes one by hand, each posted through the API's one dispatch; every verb the page may not ask, listed
as its command line at the computer; each field of every verb written by hand, generated, or left out with a reason
(OUTCOMES); and the line a form stands for, printed by the printer (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import json
import re
import secrets
import shlex
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, cast

from claude_vm.control.service import admission, api, approvals, jobs
from claude_vm.control.service.page import screens, shell
from claude_vm.schema import printer
from claude_vm.schema.words import HOST as SHARED_HOST
from claude_vm.schema.words import PLACEHOLDER, VERBS, Option, Verb, Words

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page

OPERATIONS: Final = "/operations"
HOST: Final = "host"
HAND: Final = "hand"
GENERATED: Final = "generated"
LEFT_OUT: Final = "left out"
JSON: Final = "application/json"
SHOWN_MOST: Final = 1 << 16
FIELDS_MOST: Final = 64
METHOD: Final = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*")
SCREENS: Final = {"status": "/", "settings": "/settings", "settings.set": "/settings", "destroy": "/"}
WRITTEN: Final = {
    "settings": {"name": "/settings", "value": "/settings", "reset": "/settings"},
    "destroy": {"names": "/delete", "host": "/delete", "confirm": "/delete"},
}
EVERY_VERB: Final = {
    "json": "the page draws what the operation answers: JSON is a terminal's way to read it",
    "verbosity": "how much the system layer says is a terminal's: a run's page follows its job's events whole",
    "detach": "every run the page asks is a job of the controller's, which goes on whoever follows it",
}
ONE_VERB: Final = {
    "settings": {
        "all": "/settings lists every setting the controller keeps",
        "changed": "/settings counts each role's changed settings",
        "host": "the controller keeps the fleet's settings, one value for every host",
    },
    "destroy": {
        "set": "the delete screen gives a run no --set: a destroy that needs one is asked at the computer",
        "take_over": "the delete screen takes over no other computer's run: that is asked at the computer",
    },
    "logs": {
        "follow": "a run's page follows its job's events",
        "save": "it keeps a copy in this computer's logs folder: the computer's",
    },
}
COMPUTER: Final = {
    admission.Barred.ADMINISTRATOR: "it takes the administrator's credential, which never reaches the controller",
    admission.Barred.ENROLMENT: "it makes a fleet or enrols its first device",
    admission.Barred.SECRET: "it carries a secret, which the page hands the key holder on Credentials alone",
    admission.Barred.LAPTOP: "it runs on your computer, with your editor, environment or terminal",
}
WAITS: Final = "This operation waits for an approval: give it with your passkey, and the same request runs once."
SCRIPTED: Final = "The page's script asks the passkey: open this page with scripts allowed, then run it again."
UNREAD: Final = "Not run: {said}"

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Posted = Callable[["Request", str], "int | None"]
Item = Option | Words


@dataclass(frozen=True)
class Field:
    """A generated form's field, from one property of its schema: its name, what it is (check, list or text), its label
    and help, and whether the operation needs it."""

    name: str
    kind: str
    label: str
    help: str
    needed: bool


@dataclass(frozen=True)
class Listed:
    """An operation as /operations lists it: its method, its verb's sentence, the form of its command line, whether
    that line is whole (so offered with Copy), and whether the approval list may hold it."""

    method: str
    about: str
    line: str
    whole: bool
    waits: bool


@dataclass(frozen=True)
class Elsewhere:
    """A verb the page may not ask, as /operations lists it at the computer: its sentence, why, its line's form, and
    whether that line is whole."""

    verb: str
    about: str
    why: str
    line: str
    whole: bool


def fields(row: Verb) -> dict[str, Item]:
    """The fields of row by the name a handler receives each by: its words, then its options as the parser takes
    them."""
    from claude_vm.cli import mcp_backend

    return mcp_backend.items(row)


def barred(verb: str) -> admission.Barred | None:
    """The first kind of thing the page may not call that verb is, None for a verb of the persons'."""
    return next((kind for kind, verbs in admission.BARRED.items() if verb in verbs), None)


def outcome(verb: str, name: str) -> tuple[str, str]:
    """A field's outcome on the page: (HAND, its screen), (GENERATED, "") or (LEFT_OUT, the reason)."""
    kind = barred(verb)
    if kind is not None:
        return LEFT_OUT, COMPUTER[kind]
    screen = WRITTEN.get(verb, {}).get(name)
    if screen is not None:
        return HAND, screen
    why = ONE_VERB.get(verb, {}).get(name) or EVERY_VERB.get(name)
    return (LEFT_OUT, why) if why else (GENERATED, "")


def outcomes() -> dict[tuple[str, str], tuple[str, str]]:
    """Every field of every verb of the table, with its outcome."""
    return {(verb, name): outcome(verb, name) for verb, row in VERBS.items() for name in fields(row)}


def schema(verb: str) -> dict[str, object]:
    """The JSON Schema of verb's generated form: a property for each field generated, its pattern anchored, and the
    table's sentence with its form."""
    from claude_vm.cli import mcp_backend

    row = VERBS[verb]
    made = {
        name: mcp_backend._property(item) for name, item in fields(row).items() if outcome(verb, name)[0] == GENERATED
    }
    needed = [name for name, item in fields(row).items() if name in made and isinstance(item, Words) and item.needed]
    return {"type": "object", "properties": made, "additionalProperties": False, "required": needed}


def generated(made: Mapping[str, object]) -> tuple[Field, ...]:
    """The fields of a form generated from made, a schema: a boolean a check, an array a list of one item a line, any
    other a text, each with its description as its help."""
    properties = cast("Mapping[str, Mapping[str, object]]", made.get("properties") or {})
    required = made.get("required")
    needed = {str(name) for name in required} if isinstance(required, list) else set[str]()
    shown = []
    for name, one in properties.items():
        kind = {"boolean": "check", "array": "list"}.get(str(one.get("type")), "text")
        label = name.replace("_", " ").capitalize()
        shown.append(Field(name, kind, label, str(one.get("description") or ""), name in needed))
    return tuple(shown)


def arguments(made: Mapping[str, object], posted: Mapping[str, str]) -> dict[str, object]:
    """A posted generated form's values as made's properties take them, a field left empty not given: a check given
    as true, a list one item a line, any other its text."""
    properties = cast("Mapping[str, Mapping[str, object]]", made.get("properties") or {})
    given: dict[str, object] = {}
    for name, one in properties.items():
        text = posted.get(name, "")
        kind = one.get("type")
        if kind == "boolean":
            if text:
                given[name] = True
        elif kind == "array":
            items = [line.strip() for line in text.splitlines() if line.strip()]
            if items:
                given[name] = items
        elif text:
            given[name] = text
    return given


def line(verb: str, values: Mapping[str, object], held: bool = False) -> str:
    """The line values stand for, by the printer: a form where no run took them, every value of free text its
    placeholder; where the service holds them, said whole where every value of free text is a --set the settings table
    marks public (never a secret), masked otherwise; "" where the printer writes none."""
    from claude_vm.fleet import registry

    sets = values.get("set")
    named = [str(one).partition("=")[0] for one in sets] if isinstance(sets, list) else []
    free = [name for name in printer.FREE_TEXT if values.get(name) and name != "set"]
    public = {row.name for row in registry.rows() if row.public}
    whole = held and not free and all(name in public for name in named)
    flag = None if HOST in values or not _shared(verb) else ""
    try:
        return printer.line(verb, values, refused=not whole, host_flag=flag)
    except ValueError:
        return ""


def whole(verb: str, values: Mapping[str, object], shown: str) -> bool:
    """Whether shown, a line of verb's, parses back to values, every field given and none other: a line to copy."""
    from claude_vm.cli import parse

    try:
        read = parse.read(shlex.split(shown)[1:]) if shown else None
    except (parse.Refused, ValueError, SystemExit):
        return False
    return read is not None and read.verb == verb and _given(read.values) == _given(values)


def _given(values: Mapping[str, object]) -> dict[str, object]:
    return {name: value for name, value in values.items() if value not in (None, False, [], (), 0, "")}


def _shared(verb: str) -> bool:
    return SHARED_HOST in VERBS[verb].options


def form_line(verb: str) -> str:
    """The form of verb's command line: its needed words as their placeholder, on the host its run reaches."""
    row = VERBS[verb]
    values = {row.words.field: PLACEHOLDER} if row.words is not None and row.words.needed else {}
    nothing: Mapping[str, object] = {}
    for given in (values, nothing):
        try:
            return printer.line(verb, given, refused=True, host_flag="" if _shared(verb) else None)
        except ValueError:
            continue
    return ""


def path(method: object) -> str:
    """The page's path of an operation: its screen written by hand (SCREENS), else its generated form's,
    /operations/<method>, the method held to its form; refused with ValueError otherwise."""
    if not isinstance(method, str) or METHOD.fullmatch(method) is None:
        raise ValueError("an operation's form is named by its method")
    return SCREENS.get(method) or f"{OPERATIONS}/{urllib.parse.quote(method, safe='.')}"


def listed(
    registry: Mapping[str, api.Operation], caller: api.Caller
) -> tuple[tuple[Listed, ...], tuple[Elsewhere, ...]]:
    """The operations of registry of a verb the caller may ask now (shell.may: within a review owed too), each with its
    screen, and every verb the page may not ask."""
    here = []
    for method, operation in sorted(registry.items()):
        if operation.verb is None or not shell.may(caller, method):
            continue
        of = operation.verb
        shown = form_line(of)
        here.append(Listed(method, printer.said(VERBS[of].doc), shown, whole(of, {}, shown), of in approvals.LIST))
    away = []
    for verb, row in VERBS.items():
        kind = barred(verb)
        if kind is not None:
            shown = form_line(verb)
            away.append(Elsewhere(verb, printer.said(row.doc), COMPUTER[kind], shown, whole(verb, {}, shown)))
    return tuple(here), tuple(away)


def _posted(body: bytes, allowed: Mapping[str, object]) -> dict[str, str] | None:
    try:
        pairs = urllib.parse.parse_qsl(
            body.decode("utf-8"), keep_blank_values=True, strict_parsing=bool(body), max_num_fields=FIELDS_MOST
        )
    except (UnicodeDecodeError, ValueError):
        return None
    given = dict(pairs)
    return given if len(given) == len(pairs) and set(given) <= set(allowed) else None


def routes(page: Page, caller_of: Caller, posted: Posted) -> list[Route]:
    """/operations and each operation's generated form, served to a session's caller alone, each form posted through the
    API's one dispatch as that caller: a job's run goes to its page, a read's answer is drawn, and a request the list
    names waits for its approval."""
    from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page.app import FORM, render

    def refused(status: int) -> Response:
        return PlainTextResponse("Not admitted.\n" if status in (401, 403) else "Refused.\n", status)

    async def shown(request: Request, name: str, code: int = 200, **said: object) -> Response:
        return await render(request, name, {"ceremony": "", **said}, active="operations", code=code)

    async def every(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        here, away = listed(page.api.operations, caller)
        return await shown(request, "operations.html", title="All operations", here=here, away=away)

    def operation_of(request: Request, caller: api.Caller) -> api.Operation | None:
        method = request.path_params["method"]
        operation = page.api.operations.get(method)
        if operation is None or operation.verb is None or method not in caller.methods or method in SCREENS:
            return None
        return operation

    async def drawn(
        request: Request,
        operation: api.Operation,
        code: int = 200,
        said: str = "",
        answer: str = "",
        values: Mapping[str, object] | None = None,
    ) -> Response:
        verb = str(operation.verb)
        made = schema(verb)
        ran = "" if values is None else line(verb, values, held=bool(answer))
        return await shown(
            request,
            "operation.html",
            code,
            title=operation.method,
            method=operation.method,
            about=printer.said(VERBS[verb].doc),
            fields=generated(made),
            asks=jobs.REQUEST_ID in operation.own,
            request_id=secrets.token_hex(16),
            line=form_line(verb),
            whole=whole(verb, {}, form_line(verb)),
            waits=verb in approvals.LIST,
            ran=ran,
            ran_whole=values is not None and whole(verb, values, ran),
            said=said,
            answer=answer,
        )

    async def one(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        operation = operation_of(request, caller)
        if operation is None:
            return PlainTextResponse("Not found.\n", 404)
        return await drawn(request, operation)

    async def run(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        operation = operation_of(request, caller)
        if operation is None:
            return PlainTextResponse("Not found.\n", 404)
        verb = str(operation.verb)
        made = schema(verb)
        asks = jobs.REQUEST_ID in operation.own
        given = _posted(await request.body(), {**cast("Mapping[str, object]", made["properties"]), "request_id": 0})
        if given is None or (asks and not approvals._ID.fullmatch(given.get("request_id", ""))):
            return refused(400)
        values = arguments(made, given)
        params = {**values, **({jobs.REQUEST_ID: given["request_id"]} if asks else {})}
        answer = await page.api.dispatch(api.Request(operation.method, params), caller)
        scripted = request.headers.get("accept") == JSON
        result, error = answer.get("result"), screens._mapping(answer.get("error"))
        job = screens._mapping(result).get("id") if isinstance(result, Mapping) else None
        if isinstance(job, str) and re.fullmatch(r"[0-9a-f]{16}", job):
            go = f"/runs/{job}"
            return JSONResponse({"go": go}) if scripted else RedirectResponse(go, 303)
        if isinstance(result, Mapping) or isinstance(result, list):
            text = json.dumps(result, indent=2, sort_keys=True)[:SHOWN_MOST]
            ran = line(verb, values, held=True)
            if scripted:
                return JSONResponse({"answer": text, "ran": ran, "whole": whole(verb, values, ran)})
            return await drawn(request, operation, answer=text, values=values)
        data = screens._mapping(error.get("data"))
        approval = data.get(approvals.APPROVAL)
        if data.get("code") == approvals.REQUIRED and isinstance(approval, str) and approvals._ID.fullmatch(approval):
            if scripted:
                return JSONResponse({"approval": approval, "said": WAITS}, 202)
            return await drawn(request, operation, 202, f"{WAITS} {SCRIPTED}", values=values)
        said = UNREAD.format(said=screens._text(error.get("message"), screens.LINE_MOST) or "no answer")
        if scripted:
            return JSONResponse({"said": said}, 422)
        return await drawn(request, operation, 422, said, values=values)

    async def filled(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        operation = operation_of(request, caller)
        if operation is None:
            return PlainTextResponse("Not found.\n", 404)
        verb = str(operation.verb)
        made = schema(verb)
        given = _posted(await request.body(), {**cast("Mapping[str, object]", made["properties"]), "request_id": 0})
        if given is None:
            return refused(400)
        values = arguments(made, given)
        shown = line(verb, values)
        return JSONResponse({"line": shown, "whole": whole(verb, values, shown)})

    return [
        Route(OPERATIONS, every, methods=["GET"]),
        Route(f"{OPERATIONS}/{{method}}/line", filled, methods=["POST"]),
        Route(f"{OPERATIONS}/{{method}}", one, methods=["GET"]),
        Route(f"{OPERATIONS}/{{method}}", run, methods=["POST"]),
    ]
