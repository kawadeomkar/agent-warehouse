"""The fleet's screens, / and /vm/<host>/<name>: each host's machines as cards from what the status operation answers,
its read jobs' newest documents with each one's age, and the attention list's items that no document said, every value
a machine or Proxmox supplied one line of plain text (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import math
import shlex
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from claude_vm.control.job.status_read import PERIOD
from claude_vm.control.service import api
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import VERBS, Line
from claude_vm.status import model
from claude_vm.text import one_line
from claude_vm.tui import status as drawn

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.attention import Item
    from claude_vm.control.service.page.app import Page

STATUS: Final = "status"
REMOTE_CONTROL: Final = "https://claude.ai/code"
OLD: Final = PERIOD
FIELD_MOST: Final = 120
LINE_MOST: Final = 400
LEVELS: Final = ("unread", "problem", "todo")
WARNINGS: Final = frozenset({"unread", "problem"})
DOCUMENTED: Final = "status:"
SEALED: Final = "sealed"
MACHINE: Final = "machine"
RUNNING: Final = "running"
STOPPED: Final = "stopped"
MARKS: Final = {"g": "ok", "y": "need", "r": "bad", "d": "off", "c": "off"}
GLYPHS: Final = ("● ", "○ ", "? ")
PROVIDERS: Final = (("claude", "Claude"), ("github", "GitHub"), ("tailscale", "Tailscale"))
NONE_READ: Final = "No status read has landed yet: what each machine is doing shows once one has."
UNASKED: Final = "The controller did not answer what its status reads found: {said}"
FAILED: Final = "The newest status read, job {job}, failed {ago}: what is shown is from the reads before it."
TRIED: Final = "The newest status read, job {job}, failed {ago} before any read landed."

Caller = Callable[["Request"], Awaitable[api.Caller | None]]


class Listed(Protocol):
    """The attention list, as the screens read it: its items now."""

    async def items(self) -> list[Item]: ...


@dataclass(frozen=True)
class Said:
    """A line said: its level, its text and the command that does it, an aw line the one check reads, else ""; kind
    is the attention list's where it is that list's."""

    level: str
    text: str
    command: str = ""
    kind: str = ""


@dataclass(frozen=True)
class Signin:
    """One provider's sign-in on a machine: its name, its mark (ok, need, bad or off) and its words."""

    name: str
    mark: str
    words: str


@dataclass(frozen=True)
class Age:
    """When a host's document was read: its words, whether it is older than the schedule's period, and its job."""

    words: str
    old: bool
    job: str


@dataclass(frozen=True)
class Machine:
    """A machine's card, every string one line: linked where its host and name hold to their patterns."""

    host: str
    name: str
    linked: bool
    vmid: str
    state: str
    pill: str
    adopted: bool
    signins: tuple[Signin, ...]
    remote: str
    remote_on: bool
    warnings: tuple[Said, ...]
    steps: tuple[Said, ...]
    action: Said | None
    code: str
    size: str
    age: Age


@dataclass(frozen=True)
class Group:
    """A host's machines from its newest document, its age, and the lines of the host that are of no machine."""

    host: str
    age: Age
    machines: tuple[Machine, ...]
    lines: tuple[Said, ...]


@dataclass(frozen=True)
class Fleet:
    """The fleet as the screens draw it: the page's notices, then each host's group."""

    notices: tuple[Said, ...]
    groups: tuple[Group, ...]


def held(command: object) -> str:
    """command as one line where it is an aw line the one check reads whole and the printer writes the same, else ""."""
    from claude_vm.cli import parse

    said = one_line(command, LINE_MOST) if isinstance(command, str) else ""
    try:
        read = parse.read(shlex.split(said)[1:])
        printed = printer.as_aw(Line(read.verb, read.values, None if printer.HOST in read.values else ""))
    except (parse.Refused, ValueError):
        return ""
    return said if printed == said and not read.before else ""


def path(host: object, name: object) -> str:
    """The page's path of a machine's screen, /vm/<host>/<name>, each held to its pattern and made one segment; refused
    with ValueError otherwise."""
    if not isinstance(host, str) or not isinstance(name, str) or not _linked(host, name):
        raise ValueError("a machine's screen is named by a host's name and a VM's")
    return f"/vm/{urllib.parse.quote(host, safe='')}/{urllib.parse.quote(name, safe='')}"


def _linked(host: str, name: str) -> bool:
    return patterns.full("current_host", host) and patterns.full("vm_name", name)


def ago(seconds: float) -> str:
    """How long ago seconds back was, as status says it; a time to come is now."""
    return model.ago(max(seconds, 0))


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _text(value: object, most: int = FIELD_MOST) -> str:
    return one_line(value, most) if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def _said(one: object) -> tuple[str, Said] | None:
    if not isinstance(one, Mapping) or one.get("level") not in LEVELS or not isinstance(one.get("text"), str):
        return None
    level = str(one["level"])
    return _text(one.get("vm")), Said(level, _text(one["text"]), held(one.get("command")))


def _line(verb: str, value: str, host: str = "") -> str:
    words = VERBS[verb].words
    if words is None or words.pattern is None or not patterns.full(words.pattern, value):
        return ""
    try:
        return printer.as_aw(Line(verb, {words.field: value}, host))
    except ValueError:
        return ""


def _age(at: object, now: float, job: object, tried: bool) -> Age:
    when = _number(at)
    if when is None:
        return Age("Read at a time its document does not say", True, _text(job))
    return Age(f"{'Tried' if tried else 'Read'} {ago(now - when)}", now - when > OLD, _text(job))


def _size(vm: Mapping[str, object]) -> str:
    cores, memory, disk = (_number(vm.get(key)) for key in ("vcpus", "maxmem", "maxdisk"))
    parts = [f"{int(cores)} cores"] if cores else []
    parts += [f"{model.fmt_gib(memory)} GiB memory"] if memory else []
    parts += [f"{model.fmt_gib(disk)} GiB disk"] if disk else []
    return " · ".join(parts)


def _signins(vm: Mapping[str, object], now: float) -> tuple[tuple[Signin, ...], str, bool]:
    try:
        cells = drawn.signins(vm, now)
    except (AttributeError, TypeError, ValueError, KeyError):
        return (), "not read", False
    signins = []
    for part, name in PROVIDERS:
        text, style = cells[part]
        words = text[2:] if text[:2] in GLYPHS else text
        signins.append(Signin(name, MARKS.get(style, "off"), _text(words)))
    remote, style = cells["remote_control"]
    return tuple(signins), _text(remote[2:] if remote[:2] in GLYPHS else remote), MARKS.get(style) == "ok"


def _state(vm: Mapping[str, object]) -> tuple[str, str]:
    state = _text(vm.get("state") or vm.get("status")).lower()
    if state == RUNNING:
        return "Running", "ok"
    if state == STOPPED:
        return "Stopped", ""
    return (state.capitalize() if state else "Not read"), "warn"


def _machine(
    host: str, vm: Mapping[str, object], items: Sequence[tuple[str, Said]], now: float, age: Age, several: bool
) -> Machine:
    name = _text(vm.get("name"))
    linked = _linked(host, name)
    mine = [said for of, said in items if name and of == name]
    warnings = tuple(said for said in mine if said.level in WARNINGS)
    steps = tuple(said for said in mine if said.level not in WARNINGS)
    signins, remote, on = _signins(vm, now)
    state, pill = _state(vm)
    vmid = _number(vm.get("vmid"))
    return Machine(
        host=host,
        name=name,
        linked=linked,
        vmid="" if vmid is None or vm.get("kind") == MACHINE else str(int(vmid)),
        state=state,
        pill=pill,
        adopted=vm.get("kind") == MACHINE,
        signins=signins,
        remote=remote,
        remote_on=on,
        warnings=warnings,
        steps=steps,
        action=next((said for said in (*warnings, *steps) if said.command), None),
        code=_line("code", name, host if several and linked else "") if linked else "",
        size=_size(vm),
        age=age,
    )


def _group(host: str, entry: Mapping[str, object], now: float, several: bool, tried: bool = False) -> Group:
    report = entry.get("report")
    report = report if isinstance(report, Mapping) else {}
    proxmox = report.get("proxmox")
    unread = tried or (isinstance(proxmox, Mapping) and bool(proxmox.get("unread")))
    age = _age(entry.get("read_at"), now, entry.get("read_job"), unread)
    listed = report.get("attention")
    items = [found for one in (listed if isinstance(listed, list) else []) if (found := _said(one)) is not None]
    vms = report.get("vms")
    machines = tuple(
        _machine(host, vm, items, now, age, several)
        for vm in (vms if isinstance(vms, list) else [])
        if isinstance(vm, Mapping)
    )
    names = {machine.name for machine in machines if machine.name}
    lines = tuple(said for of, said in items if of not in names)
    return Group(_text(host), age, machines, lines)


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _noticed(item: Item) -> Said:
    level = item.line.get("level")
    return Said(str(level or "problem"), _text(item.line.get("text")), held(item.line.get("command")), item.kind)


def fleet(answer: Mapping[str, object], now: float, listed: Sequence[Item] = ()) -> Fleet:
    """The fleet from the status operation's answer at now and the attention list's items: each host's newest
    document, else the failed read's line where none succeeded, and the list's items of no document not dismissed."""
    notices = [_noticed(item) for item in listed if not item.kind.startswith(DOCUMENTED) and item.dismissed_at is None]
    result = answer.get("result")
    if not isinstance(result, Mapping):
        message = _mapping(answer.get("error")).get("message")
        return Fleet((*notices, Said("unread", UNASKED.format(said=_text(message) or "no answer"))), ())
    now = _number(result.get("now")) or now
    hosts, failed = _mapping(result.get("hosts")), result.get("failed")
    several = len(hosts) > 1
    groups = [_group(str(host), _mapping(hosts[host]), now, several) for host in sorted(hosts)]
    if isinstance(failed, Mapping):
        job, ended = _text(failed.get("read_job")), _number(failed.get("ended_at"))
        when = "at a time it does not say" if ended is None else ago(now - ended)
        notices.append(Said("problem", (FAILED if groups else TRIED).format(job=job, ago=when), _line("logs", job)))
        tried: Mapping[str, object] = {} if groups else _mapping(failed.get("hosts"))
        groups += [
            _group(str(host), {"read_job": job, "read_at": ended, "report": tried[host]}, now, len(tried) > 1, True)
            for host in sorted(tried)
        ]
    elif not groups:
        notices.append(Said("todo", NONE_READ))
    return Fleet(tuple(notices), tuple(groups))


def routes(page: Page, caller_of: Caller, clock: Callable[[], float]) -> list[Route]:
    """The screens' routes, each served only to a session's caller and reading the fleet through the API's dispatch of
    status, as that caller."""
    from starlette.responses import PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    async def read(request: Request) -> Fleet | Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        answer = await page.api.dispatch(api.Request(STATUS, {}), caller)
        listed = await page.attention.items() if page.attention is not None else []
        return fleet(answer, clock(), listed)

    def shown(request: Request, name: str, **said: object) -> Response:
        context = {"ceremony": "", **said}
        return request.app.state.templates.TemplateResponse(request, name, context)

    async def whole(request: Request) -> Response:
        found = await read(request)
        if not isinstance(found, Fleet):
            return found
        return shown(request, "fleet.html", title="Fleet", fleet=found)

    async def one(request: Request) -> Response:
        host, name = request.path_params["host"], request.path_params["name"]
        if not patterns.full("current_host", host) or not patterns.full("vm_name", name):
            return PlainTextResponse("Not found.\n", 404)
        found = await read(request)
        if not isinstance(found, Fleet):
            return found
        machines = [m for group in found.groups if group.host == host for m in group.machines if m.name == name]
        if len(machines) != 1:
            return PlainTextResponse("Not found.\n", 404)
        return shown(request, "machine.html", title=name, machine=machines[0])

    return [Route("/", whole, methods=["GET"]), Route("/vm/{host}/{name}", one, methods=["GET"])]
