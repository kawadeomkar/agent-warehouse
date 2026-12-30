"""The delete screen and the approval's page: /delete draws the machines named, the names typed above them, and asks
destroy with those names as typed; /approvals/<id> draws an approval as approval.get answers it and asks the passkey,
the assertion relayed through /call to approval.approve as it arrived, and its Refuse form posts to
/approvals/<id>/refuse, approval.refuse with no passkey (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import math
import secrets
import time
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import verbs
from claude_vm.control.service import (
    api,
    approvals,
    controller,
    controls,
    credentials,
    jobs,
    passkeys,
    retiring,
    saves,
    settings,
)
from claude_vm.control.service.page import runs, screens
from claude_vm.fleet import overrides
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import VERBS, Line
from claude_vm.text import one_line

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page
    from claude_vm.control.service.page.shell import Nav

DELETE: Final = "/delete"
FIELDS: Final = ("names", "host", "confirm", "request_id")
QUERY: Final = frozenset({"names", "host"})
KINDS: Final = {"computer": "a computer", "agent": "an agent: it can ask, never approve", "editor": "an editor"}
NOT_FOUND: Final = "{name}: no machine of that name in {where}"
SEVERAL: Final = "{name} is on more than one host: delete it from its own machine's screen"
ADOPTED: Final = "{name} is an adopted machine: it is released, never deleted"
HOSTS: Final = "The names are on more than one host: delete each host's machines apart"
UNANSWERED: Final = "The controller did not answer what its status reads found, so nothing is named to delete"
UNWAITING: Final = (
    "No approval waits under that ID: given already, refused, ended, never made, or asked or approved by a device or"
    " passkey since revoked or removed"
)
REFUSING: Final = (jobs.REQUEST_ID,)
STARTED: Final = "The controller started job {job}."
SAVE: Final = "destroy_save_sessions"
RELEASE: Final = "destroy_release"
UNRECORDED: Final = "destroy_allow_unrecorded"
TAKE_OVER: Final = "take_over"
SAVED: Final = (
    "Claude Code sessions and their auto memory: saved first, sealed on the controller for your computer to collect,"
    " unless the host's destroy_save_sessions is off"
)
SAVED_SET: Final = (
    "Claude Code sessions and their auto memory: saved first, sealed on the controller for your computer to collect"
    " (--set {said})"
)
UNSAVED: Final = "Claude Code sessions and their auto memory: deleted unsaved (--set {said})"
RELEASED: Final = "Released from Claude, GitHub and Tailscale, unless the host's destroy_release is off"
RELEASED_SET: Final = "Released from Claude, GitHub and Tailscale (--set {said})"
UNRELEASED: Final = "Not released from Claude, GitHub or Tailscale (--set {said})"
GIVEN: Final = "{said}, given for this run"
UNRECORDED_SET: Final = "A VM with no record of this fleet's is deleted too (--set {said})"
TAKEN_OVER: Final = "Goes on where another computer's run is recorded on a machine (--take-over)"
STOPPED: Final = "started for the save unless destroy_save_sessions is off, then deleted"
UNREAD_SET: Final = "The run refuses this request's --set words as given ({said}), so it deletes nothing"
SERVICE_OWN: Final = frozenset({verbs.HOSTED, verbs.MANY, verbs.SEALED, jobs.THEN})
ACTED: Final = {
    passkeys.REVOKE: "Revoke {device}?",
    controller.ADD: "Add a device of kind {kind}?",
    controller.UPDATE: "Update the controller to {version}?",
    controller.REBOOT: "Reboot the controller?",
    retiring.LIFT: "Lift {holder}'s retire hold on the controller, which then starts jobs again?",
    retiring.REKEY: "Re-key the controller's store, so that no copy of a hand-back's wrap opens what it seals after?",
    controller.SET: "Set {device} to wait for a person on {approve}?",
    names.START_SIGNIN: "Start a sign-in on {machine}?",
    settings.SET: "Change the setting {name}?",
    controls.REMOVE: "Remove a passkey?",
    saves.UNKEEP: "Remove the recovery key {fingerprint}?",
    controls.MACHINES: "Set the machines {device} holds?",
    controls.FREE: "Free the name {name} from the agents' cap?",
    credentials.REPLACE: "Replace the secret {name}?",
    credentials.REMOVE: "Remove the secret {name}?",
    names.MAKE_GITHUB_APP: "Replace the GitHub App?",
    names.RETIRE_HANDED: "Release every secret of the controller's store to {device}, the computer retiring it?",
}
DIGEST_SHOWN: Final = 16

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Posted = Callable[["Request", str], "int | None"]


@dataclass(frozen=True)
class Going:
    """A machine a deletion reaches, every string one line: its name, host, VMID, state, and identity where known."""

    name: str
    host: str
    vmid: str
    state: str = ""
    identity: str = ""


@dataclass(frozen=True)
class Delete:
    """The delete screen: the names asked, their host, the machines found, what stops the deletion, the aw line, the
    request's ID, what the controller refused of the last try or the job it started, and what goes with each VM."""

    names: tuple[str, ...]
    host: str
    going: tuple[Going, ...]
    problems: tuple[str, ...]
    command: str
    request: str
    said: str = ""
    started: str = ""
    effects: tuple[str, ...] = (SAVED, RELEASED)
    stopped: str = STOPPED


@dataclass(frozen=True)
class Asked:
    """An approval as its page draws it: its ID, a title (by ACTED: an act's, or the App's), the asking device and its
    kind's words, the machines, the aw line of a verb's own job, its arguments listed, what a destroy does to the
    sessions and the releases, the digest whole and shortened, its end, whether the person types the names, and the
    names compared."""

    approval: str
    title: str
    agent: bool
    device: str
    kind: str
    going: tuple[Going, ...]
    command: str
    method: str
    arguments: tuple[str, ...]
    effects: tuple[str, ...]
    digest: str
    short: str
    ends: str
    minutes: int
    typed: bool
    names: str


def named(value: object) -> tuple[str, ...] | None:
    """The names of a delete's query, comma-separated, each held to its pattern and given once; None otherwise."""
    if not isinstance(value, str) or not value:
        return None
    parts = tuple(value.split(","))
    if len(set(parts)) != len(parts) or not all(patterns.full("vm_name", part) for part in parts):
        return None
    return parts


def _told(said: tuple[str, str] | None, unset: str, on: str, off: str) -> str:
    if said is None:
        return unset
    value, word = said
    chosen = on if value in overrides.TRUE else off if value in overrides.FALSE else GIVEN
    return chosen.format(said=word)


def effects(arguments: Mapping[str, object]) -> tuple[str, ...]:
    """What a destroy's arguments do to the sessions and the releases: each --set of a setting a destroy takes as the
    run reads it (overrides.run_values), the host's settings where none is, and --take-over; where the run refuses the
    --set words, that alone."""
    given = arguments.get("set")
    words = [str(word) for word in given] if isinstance(given, list) else []
    try:
        read = overrides.run_values(words, secrets=(), environ={})
    except (overrides.Refused, KeyError, TypeError, ValueError):
        return (UNREAD_SET.format(said=one_line(" ".join(words), None)),)
    told: dict[str, tuple[str, str]] = {}
    for word in words:
        name = word.partition("=")[0]
        value = read.get(name)
        told[name] = ("true" if value is True else "false" if value is False else "", one_line(word, None))
    said = [
        _told(told.get(SAVE), SAVED, SAVED_SET, UNSAVED),
        _told(told.get(RELEASE), RELEASED, RELEASED_SET, UNRELEASED),
    ]
    if UNRECORDED in told:
        said.append(_told(told[UNRECORDED], "", UNRECORDED_SET, GIVEN))
    if arguments.get(TAKE_OVER) is True:
        said.append(TAKEN_OVER)
    return tuple(one for one in said if one)


def _listed(arguments: Mapping[str, object]) -> tuple[str, ...]:
    listed = []
    for name in sorted(arguments):
        value = arguments[name]
        shown = ", ".join(map(str, value)) if isinstance(value, list) else "yes" if value is True else str(value)
        listed.append(one_line(f"{name}: {shown}", None))
    return tuple(listed)


def _destroy_line(names_given: Sequence[str], host: str) -> str:
    try:
        return printer.as_aw(Line("destroy", {"names": list(names_given)}, host))
    except ValueError:
        return ""


def found(fleet: screens.Fleet, names_given: Sequence[str], host: str) -> tuple[tuple[Going, ...], tuple[str, ...]]:
    """The machines of fleet the names reach, on host where given, and each reason the deletion cannot be asked."""
    if not fleet.answered:
        return (), (UNANSWERED,)
    where = f"{host}'s newest status read" if host else "the newest status reads"
    going: list[Going] = []
    problems: list[str] = []
    for name in names_given:
        matches = [
            machine
            for group in fleet.groups
            if not host or group.host == host
            for machine in group.machines
            if machine.name == name
        ]
        if not matches:
            problems.append(NOT_FOUND.format(name=name, where=where))
        elif len(matches) > 1:
            problems.append(SEVERAL.format(name=name))
        elif matches[0].adopted:
            problems.append(ADOPTED.format(name=name))
        else:
            one = matches[0]
            going.append(Going(one.name, one.host, one.vmid, one.state))
    if len({one.host for one in going}) > 1:
        problems.append(HOSTS)
    return tuple(going), tuple(problems)


def asking(fleet: screens.Fleet, names_given: Sequence[str], host: str, said: str = "", started: str = "") -> Delete:
    """The delete form's facts, as /delete and a machine's dialog both draw them: the machines of fleet the names reach
    on host, what stops the deletion, the aw line, a fresh request's ID, and said and started of the last post."""
    going, problems = found(fleet, names_given, host)
    host = going[0].host if going and not problems else host
    line, request_id = _destroy_line(names_given, host), secrets.token_hex(16)
    return Delete(tuple(names_given), host, going, problems, line, request_id, said, started)


def _titled(method: str, arguments: Mapping[str, object]) -> str:
    said = {name: screens._text(value) for name, value in arguments.items()}
    try:
        return ACTED[method].format_map(said)
    except KeyError:
        return f"Approve {method}?"


def now_state(fleet: screens.Fleet | None, host: str, name: str, vmid: str) -> str:
    """The machine's state as fleet's newest read of it had it, with that read's age; screens.NOT_READ where no one
    machine of fleet has its name and VMID (on host where given). Shown beside, never signed, since it changes."""
    groups = () if fleet is None else fleet.groups
    found = [
        (group.age, one)
        for group in groups
        if not host or group.host == host
        for one in group.machines
        if one.name == name and one.vmid == vmid
    ]
    if len(found) != 1:
        return screens.NOT_READ
    age, one = found[0]
    return f"{one.state.lower()}, {age.words[:1].lower()}{age.words[1:]}"


def asked(result: Mapping[str, object], kind: str, now: float, fleet: screens.Fleet | None = None) -> Asked:
    """The approval's page from approval.get's result and the asking device's kind, at now,
    each machine with its state as fleet's newest read had it (card L38/L10)."""
    operation = result.get("operation")
    operation = operation if isinstance(operation, Mapping) else {}
    arguments = operation.get("arguments")
    arguments = arguments if isinstance(arguments, Mapping) else {}
    verb, method = screens._text(operation.get("verb")), screens._text(operation.get("method"))
    host = screens._text(arguments.get(printer.HOST)) or screens._text(arguments.get(verbs.HOSTED))
    jobbed = verb in VERBS and verb == method and verb != approvals.ACTS
    fields = api._fields(VERBS[verb]) if jobbed else {}
    own = {key: value for key, value in arguments.items() if (key in fields if jobbed else key not in SERVICE_OWN)}
    listed = operation.get(jobs.MACHINES)
    rows = [one for one in (listed if isinstance(listed, list) else []) if isinstance(one, Mapping)]
    going = tuple(
        Going(name, host, vmid, now_state(fleet, host, name, vmid), screens._text(one.get("identity")))
        for one in rows
        for name, vmid in [(screens._text(one.get("name")), screens._text(one.get("vmid")))]
    )
    agent = kind == approvals.AGENT
    typed = verb in approvals.TYPED and approvals.CONFIRM not in arguments
    what = going[0].name if len(going) == 1 else f"{len(going)} machines"
    on = f" on {host}" if host else ""
    if verb in approvals.TYPED:
        title = f"An agent asks to delete {what}{on}" if agent else f"Delete {what}{on}?"
    else:
        title = _titled(method, own) if not jobbed else f"Approve {method}?"
    values = {key: value for key, value in own.items() if key != printer.HOST}
    try:
        command = one_line(printer.line(verb, values, refused=False, host_flag=host or None), None) if jobbed else ""
    except (KeyError, TypeError, ValueError):
        command = ""
    digest = screens._text(result.get("digest"), 64)
    expires = screens._number(result.get("expires_at"))
    ends = "" if expires is None else time.strftime("%H:%M UTC", time.gmtime(expires))
    minutes = 0 if expires is None else max(0, math.ceil((expires - now) / 60))
    short = " ".join(digest[at : at + 4] for at in range(0, DIGEST_SHOWN, 4))
    device = screens._text(operation.get("device"))
    return Asked(
        approval=screens._text(result.get(approvals.APPROVAL), 64),
        title=title,
        agent=agent,
        device=device,
        kind=KINDS.get(str(kind), str(kind)),
        going=going,
        command=command,
        method=method,
        arguments=_listed({**own, **({printer.HOST: host} if host else {})}),
        effects=effects(own) if verb in approvals.TYPED else (),
        digest=digest,
        short=f"{short} …" if digest else "",
        ends=ends,
        minutes=minutes,
        typed=typed,
        names=",".join(one.name for one in going),
    )


def routes(page: Page, caller_of: Caller, posted: Posted, clock: Callable[[], float]) -> list[Route]:
    """The delete screen's and the approval page's routes, served to a session's caller alone, every request of the
    service's made through the API's one dispatch as that caller."""
    from starlette.responses import PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page.app import FORM, form, render

    async def shown(
        request: Request, name: str, code: int = 200, *, active: Nav | None, back: str | None = None, **said: object
    ) -> Response:
        return await render(request, name, said, active=active, code=code, back=back)

    def refused(status: int) -> Response:
        return PlainTextResponse("Not admitted.\n" if status in (401, 403) else "Refused.\n", status)

    async def drawn(
        request: Request,
        caller: api.Caller,
        names_given: tuple[str, ...],
        host: str,
        said: str = "",
        code: int = 200,
        started: str = "",
    ) -> Response:
        fleet = screens.fleet(await page.api.dispatch(api.Request(screens.STATUS, {}), caller), clock())
        delete = asking(fleet, names_given, host, said, started)
        code = code if fleet.answered else 503
        title = names_given[0] if len(names_given) == 1 else f"{len(names_given)} machines"
        context = {"ceremony": "delete", "title": f"Delete {title}", "delete": delete}
        back = f"{DELETE}?{urllib.parse.urlencode({'names': ','.join(names_given), 'host': host})}"
        return await shown(request, "delete.html", code, active="fleet", back=back, **context)

    async def delete_page(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        query = request.query_params
        if set(query) - QUERY or any(len(query.getlist(key)) != 1 for key in query):
            return refused(400)
        names_given, host = named(query.get("names")), query.get("host", "")
        if names_given is None or (host and not patterns.full("current_host", host)):
            return PlainTextResponse("Not found.\n", 404)
        return await drawn(request, caller, names_given, host)

    async def delete(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        given = form(await request.body(), FIELDS)
        names_given = None if given is None else named(given["names"])
        if given is None or names_given is None or not patterns.full("current_host", given["host"]):
            return refused(400)
        params = {"names": list(names_given), "host": given["host"], "confirm": given["confirm"]}
        answer = await page.api.dispatch(
            api.Request(names.DESTROY, {**params, "request_id": given["request_id"]}), caller
        )
        error = answer.get("error")
        data = error.get("data") if isinstance(error, Mapping) else None
        approval = data.get(approvals.APPROVAL) if isinstance(data, Mapping) else None
        if isinstance(approval, str) and approvals._ID.fullmatch(approval) is not None:
            return RedirectResponse(f"{approvals.PAGE}{approval}", 303)
        said = screens._text(error.get("message"), screens.LINE_MOST) if isinstance(error, Mapping) else ""
        result = answer.get("result")
        job = screens._text(result.get("id")) if isinstance(result, Mapping) and not error else ""
        if job:
            return await drawn(request, caller, names_given, given["host"], started=STARTED.format(job=job))
        return await drawn(request, caller, names_given, given["host"], said, 422 if error else 200)

    async def approving(
        request: Request, code: int = 200, drawn: Asked | None = None, said: str = "", *, refused: bool = False
    ) -> Response:
        ceremony = "approve" if drawn is not None and not refused else ""
        refusing = secrets.token_hex(16) if ceremony else ""
        context = {"ceremony": ceremony, "title": "Approve", "asked": drawn, "said": said}
        return await shown(request, "approve.html", code, active=None, refusing=refusing, refused=refused, **context)

    async def unshown(request: Request, error: object) -> Response:
        data = error.get("data") if isinstance(error, Mapping) else None
        code = data.get("code") if isinstance(data, Mapping) else None
        status = {"approval.unknown": 404, "method.not_admitted": 403, "internal": 503}.get(str(code), 409)
        said = screens._text(error.get("message"), screens.LINE_MOST) if isinstance(error, Mapping) else ""
        return await approving(request, status, said=UNWAITING if code == "approval.unknown" else said)

    async def facts(result: Mapping[str, object], fleet: screens.Fleet | None) -> Asked | None:
        operation = result.get("operation")
        device = operation.get("device") if isinstance(operation, Mapping) else None
        kind = await page.admission.kind(device) if isinstance(device, str) else None
        return None if kind is None else asked(result, kind, clock(), fleet)

    async def approval_page(request: Request) -> Response:
        caller = await caller_of(request)
        approval = request.path_params["approval"]
        if caller is None:
            back = f"#{approvals.PAGE}{approval}" if approvals._ID.fullmatch(approval) else ""
            return RedirectResponse(f"/signin{back}", 303)
        if approvals._ID.fullmatch(approval) is None:
            return PlainTextResponse("Not found.\n", 404)
        answer = await page.api.dispatch(api.Request(approvals.GET, {approvals.APPROVAL: approval}), caller)
        result = answer.get("result")
        if not isinstance(result, Mapping):
            return await unshown(request, answer.get("error"))
        fleet = screens.fleet(await page.api.dispatch(api.Request(screens.STATUS, {}), caller), clock())
        drawn = await facts(result, fleet)
        if drawn is None:
            return await approving(request, 404, said=UNWAITING)
        return await approving(request, drawn=drawn)

    async def refuse(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        approval = request.path_params["approval"]
        if approvals._ID.fullmatch(approval) is None:
            return PlainTextResponse("Not found.\n", 404)
        given = form(await request.body(), REFUSING)
        if given is None or api._ID.fullmatch(given[jobs.REQUEST_ID]) is None:
            return refused(400)
        held = await page.api.dispatch(api.Request(approvals.GET, {approvals.APPROVAL: approval}), caller)
        asking = {approvals.APPROVAL: approval, jobs.REQUEST_ID: given[jobs.REQUEST_ID]}
        answer = await page.api.dispatch(api.Request(approvals.REFUSE, asking), caller)
        if "result" not in answer:
            return await unshown(request, answer.get("error"))
        result = held.get("result")
        drawn = await facts(result, None) if isinstance(result, Mapping) else None
        if drawn is not None:
            going = tuple(replace(one, state="") for one in drawn.going)
            drawn = replace(drawn, going=going)
        return await approving(request, drawn=drawn, refused=True)

    return [
        Route(DELETE, delete_page, methods=["GET"]),
        Route(DELETE, delete, methods=["POST"]),
        Route(f"{approvals.PAGE}{{approval}}", approval_page, methods=["GET"]),
        Route(f"{approvals.PAGE}{{approval}}{runs.REFUSE}", refuse, methods=["POST"]),
    ]
