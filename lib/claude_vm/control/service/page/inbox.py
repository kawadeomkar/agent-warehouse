"""The Inbox, /inbox: what waits for a person, read once through inbox.read as the session's caller, or, while a review
is owed, approval.list alone, which the review admits, both through shell.read so that no refusal is written: the
approvals with Review and Refuse, the sign-ins that wait with their run, the attention list's lines with each one's
road or Copy, the setup tasks left, and this device's notifications switch, Setup's own form; every value one line
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import math
import secrets
import shlex
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from claude_vm.control.service import api, approvals, inbox, setup
from claude_vm.control.service.page import deleting, screens, shell, tasks
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import VERBS

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page

PATH: Final = "/inbox"
UNASKED: Final = "The controller did not answer what waits for you: {said}"
LEVELS: Final = ("problem", "todo")

Caller = Callable[["Request"], Awaitable[api.Caller | None]]


@dataclass(frozen=True)
class Asked:
    """An approval that waits, as its row draws it: its ID, what it asks, the asking device and its kind's words, the
    whole minutes left (None: not said), and its Refuse: the form's ID, its dialog's and heading's, and the request's
    ID the form posts."""

    approval: str
    title: str
    device: str
    kind: str
    minutes: int | None
    form: str
    dialog: str
    heading: str
    request_id: str


@dataclass(frozen=True)
class Signing:
    """A sign-in that waits for its code: its machine, the job whose run shows it, and the whole minutes left (None:
    not said)."""

    machine: str
    job: str
    minutes: int | None


@dataclass(frozen=True)
class Todo:
    """A line of the attention list: its machine and host where known, whether they are linked, and the line said, its
    road where its command has one the caller may ask."""

    name: str
    host: str
    linked: bool
    said: screens.Said


@dataclass(frozen=True)
class Left:
    """A setup task left: its title and status."""

    title: str
    status: str


@dataclass(frozen=True)
class Inbox:
    """What waits, as the Inbox draws it, each section in its order; whether the approvals stopped at the list's most,
    and the page's own line where the read was refused."""

    approvals: tuple[Asked, ...] = ()
    waiting: tuple[Signing, ...] = ()
    todo: tuple[Todo, ...] = ()
    setup: tuple[Left, ...] = ()
    capped: bool = False
    said: str = ""

    @property
    def needs(self) -> str:
        """How many things need the person, the approvals, the sign-ins and the lines, with + where the approvals
        stopped at the list's most."""
        count = len(self.approvals) + len(self.waiting) + len(self.todo)
        return f"{count}+" if self.capped else str(count)

    @property
    def sub(self) -> str:
        """The line under the heading: how many things need the person, then how many setup tasks are left."""
        count = len(self.approvals) + len(self.waiting) + len(self.todo)
        said = [f"{self.needs} {'thing needs' if count == 1 and not self.capped else 'things need'} you"]
        left = len(self.setup)
        return " · ".join([*said, *([f"{left} setup {'task' if left == 1 else 'tasks'} left"] if left else [])])


def minutes(expires_at: object, now: float) -> int | None:
    """The whole minutes from now to expires_at, rounded up and never below 0; None where it is no number."""
    ends = screens._number(expires_at)
    return None if ends is None else max(0, math.ceil((ends - now) / 60))


def titled(operation: Mapping[str, object], agent: bool) -> str:
    """What an approval asks, from approval.list's decoded operation: a deletion by its names and host, as its page
    says it; a verb's job by its verb and names; an act by its title (deleting._titled)."""
    verb, method = screens._text(operation.get("verb")), screens._text(operation.get("method"))
    listed = operation.get("names")
    named = [screens._text(one) for one in listed] if isinstance(listed, list) else []
    what = named[0] if len(named) == 1 else f"{len(named)} machines" if named else ""
    host = screens._text(operation.get("host"))
    on = f" on {host}" if host else ""
    if verb in approvals.TYPED:
        return f"An agent asks to delete {what}{on}" if agent else f"Delete {what}{on}?"
    if verb in VERBS and verb == method and verb != approvals.ACTS:
        return f"Approve {verb}{f' of {what}' if what else ''}{on}?"
    return deleting._titled(method, {"machine": what, "name": what})


def _asked(at: int, item: Mapping[str, object], now: float) -> Asked | None:
    approval = item.get(approvals.APPROVAL)
    if not isinstance(approval, str) or approvals._ID.fullmatch(approval) is None:
        return None
    operation, asker = item.get("operation"), item.get("asker")
    operation = operation if isinstance(operation, Mapping) else {}
    asker = asker if isinstance(asker, Mapping) else {}
    kind = screens._text(asker.get("kind"))
    title = titled(operation, kind == approvals.AGENT)
    device, words = screens._text(asker.get("device")), deleting.KINDS.get(kind, kind)
    ends = minutes(item.get("expires_at"), now)
    marks = (f"refusing-{at}", f"refuse-{at}", f"refuse-{at}-title")
    return Asked(approval, title, device, words, ends, *marks, secrets.token_hex(16))


def _signing(item: Mapping[str, object], now: float) -> Signing | None:
    job, machine = item.get("job_id"), screens._text(item.get("machine"))
    if not isinstance(job, str) or not patterns.full("job_id", job) or not machine:
        return None
    return Signing(machine, job, minutes(item.get("expires_at"), now))


def _host(command: str, hosts: Sequence[str]) -> str:
    """The host a line names by its --host, else the fleet's one host where it has one alone; "" otherwise."""
    from claude_vm.cli import parse

    given = parse.read(shlex.split(command)[1:]).values.get(printer.HOST) if command else None
    if isinstance(given, str) and given:
        return given
    return hosts[0] if len(hosts) == 1 else ""


def _todo(line: Mapping[str, object], hosts: Sequence[str], offered: frozenset[str]) -> Todo | None:
    """A line of the attention list as the Inbox draws it: its command's road by S1's screens.road on the line's host,
    where one is known (no road is given for a line of no host, so a name two hosts hold never gets GitHub's or
    Tailscale's sign-in, whose lines name no host), else Copy where held() keeps it."""
    level, text = line.get("level"), line.get("text")
    if level not in LEVELS or not isinstance(text, str):
        return None
    said = screens._told(str(level), text, line.get("command"))
    name, host = screens._text(line.get("vm")), _host(said.command, hosts)
    road = screens.road(said.command, host, offered) if said.command and host else None
    linked = bool(name and host and screens._linked(host, name))
    return Todo(name, host, linked, replace(said, road=road))


def _mapped(value: object) -> list[Mapping[str, object]]:
    return [one for one in value if isinstance(one, Mapping)] if isinstance(value, list) else []


def inboxed(
    answer: Mapping[str, object], now: float, offered: frozenset[str] = frozenset(), hosts: Sequence[str] = ()
) -> Inbox:
    """The Inbox from what inbox.read (or approval.list alone) answers at now: each approval with its Refuse, each
    sign-in that waits with its run, each problem and to-do with its road (offered being what the caller may ask, on
    hosts, the fleet's), and each setup task left; the page's own line where the answer is an error."""
    result = answer.get("result")
    if not isinstance(result, Mapping):
        error = answer.get("error")
        message = error.get("message") if isinstance(error, Mapping) else None
        return Inbox(said=UNASKED.format(said=screens._text(message, screens.LINE_MOST) or "no answer"))
    asked = (_asked(at, item, now) for at, item in enumerate(_mapped(result.get(inbox.APPROVALS)), 1))
    signing = (_signing(item, now) for item in _mapped(result.get(inbox.WAITING)))
    todo = (_todo(line, hosts, offered) for line in _mapped(result.get(inbox.TODO)))
    left = [
        Left(setup.BY_NAME[name].title, screens._text(task.get("status")))
        for task in _mapped(result.get(inbox.SETUP))
        for name in [str(task.get("task"))]
        if name in setup.BY_NAME
    ]
    return Inbox(
        tuple(one for one in asked if one is not None),
        tuple(one for one in signing if one is not None),
        tuple(one for one in todo if one is not None),
        tuple(left),
        result.get("capped") is True,
    )


def switch(answer: Mapping[str, object]) -> tasks.Shown | None:
    """This device's notifications task from what setup.tasks answers, as Setup draws it, where it may be answered;
    None where it cannot start yet, or the answer is an error."""
    drawn, notice, _ = tasks.shown(answer)
    found = [one for one in drawn if one.task.name == setup.NOTIFICATIONS and one.task.fields]
    return None if notice or not found or found[0].status == setup.Status.CANNOT else found[0]


def routes(page: Page, caller_of: Caller, clock: Callable[[], float]) -> list[Route]:
    """GET /inbox, served to a session's caller alone: inbox.read once as that caller, its count the shell's badge, or,
    while a review is owed, approval.list alone; the lines' roads as the fleet offers them; and setup.tasks for this
    device's notifications switch where the caller may read it."""
    from starlette.responses import RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page.app import render

    async def listed(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        whole = shell.may(caller, inbox.READ)
        answer = await shell.read(page.api, caller, inbox.READ if whole else approvals.WAITING)
        result = answer.get("result")
        lines = result.get(inbox.TODO) if whole and isinstance(result, Mapping) else None
        offered = await screens.offered_to(page, caller) if lines else frozenset[str]()
        hosts = tuple((None if page.hosts is None else await page.hosts()) or ()) if lines else ()
        seen = inboxed(answer, clock(), offered, hosts)
        notify = switch(await shell.read(page.api, caller, setup.TASKS)) if shell.may(caller, setup.TASKS) else None
        context = {"ceremony": "", "title": "Inbox", "inbox": seen, "notify": notify, "push_key": page.push_key or ""}
        tally = shell.totalled(answer) if whole else None
        return await render(request, "inbox.html", context, active="inbox", tally=tally)

    return [Route(PATH, listed, methods=["GET"])]
