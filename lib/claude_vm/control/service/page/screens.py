"""The fleet's screens, / and /vm/<host>/<name>: each host's machines as cards from what the status operation answers,
its read jobs' newest documents with each one's age, and the attention list's items that no document said, every value
a machine or Proxmox supplied one line of plain text (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import math
import shlex
import time
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final, Protocol

from claude_vm.control.job.status_read import DEADLINE_MOST, PERIOD
from claude_vm.control.service import api, attention, schedule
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
OLD: Final = PERIOD + schedule.STEP + DEADLINE_MOST
SKEW: Final = 60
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
NOT_READ: Final = "not read"
GLYPHS: Final = ("● ", "○ ", "? ")
PROVIDERS: Final = (("claude", "Claude"), ("github", "GitHub"), ("tailscale", "Tailscale"))
NONE_READ: Final = "No status read has landed yet: what each machine is doing shows once one has."
UNASKED: Final = "The controller did not answer what its status reads found: {said}"
FAILED: Final = "The newest status read, job {job}, failed {ago}: what is shown is from the reads before it."
TRIED: Final = "The newest status read, job {job}, failed {ago} before any read landed."
MISSED: Final = "The newest status read, job {newest}, did not read {host}: what is shown is from job {job}."
UNSAID: Final = "Read at a time its document does not say"
AHEAD: Final = "{word} at a time to come, by this controller's clock"
STOPPED_SIGNINS: Final = "not read: it is {state}"

Caller = Callable[["Request"], Awaitable[api.Caller | None]]


class Listed(Protocol):
    """The attention list, as the screens read it: its items now."""

    async def items(self) -> list[Item]: ...


@dataclass(frozen=True)
class Said:
    """A line said: its level, its text, the command that does it as said (shown), that command where held keeps it,
    else "" (command, the one given Copy); kind is the attention list's where it is that list's."""

    level: str
    text: str
    command: str = ""
    kind: str = ""
    shown: str = ""


@dataclass(frozen=True)
class Signin:
    """One provider's sign-in on a machine: its name, its mark (ok, need, bad or off) and its words."""

    name: str
    mark: str
    words: str


@dataclass(frozen=True)
class Age:
    """When a host's document was read: its words, whether it is old (OLD), its job, the time itself (at, ISO 8601, and
    clock, as a person reads it), and where the newest read did not read the host, the line that says so."""

    words: str
    old: bool
    job: str
    at: str = ""
    clock: str = ""
    missed: str = ""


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
    """The fleet as the screens draw it: the page's notices, then each host's group; answered, whether status did."""

    notices: tuple[Said, ...]
    groups: tuple[Group, ...]
    answered: bool = True


def held(command: object) -> str:
    """command where it is an aw line the one check reads whole and the printer writes the same, its host given as the
    host's flag where the verb takes one, as status prints it; else ""."""
    from claude_vm.cli import parse

    said = one_line(command, LINE_MOST) if isinstance(command, str) else ""
    try:
        read = parse.read(shlex.split(said)[1:])
    except (parse.Refused, ValueError):
        return ""
    host = read.values.get(printer.HOST)
    rest = {key: value for key, value in read.values.items() if key != printer.HOST}
    for values, flag in ((read.values, ""), *([(rest, host)] if isinstance(host, str) and host else [])):
        try:
            if printer.line(read.verb, values, refused=False, host_flag=flag) == said:
                return said
        except ValueError:
            continue
    return ""


def _told(level: str, text: object, command: object = "", kind: str = "") -> Said:
    shown = one_line(command, LINE_MOST) if isinstance(command, str) else ""
    return Said(level, _text(text), held(shown), kind, shown)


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
    return _text(one.get("vm")), _told(str(one["level"]), one["text"], one.get("command"))


def _line(verb: str, value: str, host: str = "") -> str:
    words = VERBS[verb].words
    if words is None or words.pattern is None or not patterns.full(words.pattern, value):
        return ""
    try:
        return printer.as_aw(Line(verb, {words.field: value}, host))
    except ValueError:
        return ""


def _age(at: object, now: float, job: object, tried: bool) -> Age:
    when, job = _number(at), _text(job)
    if when is None:
        return Age(UNSAID, True, job)
    try:
        stamp = time.gmtime(when)
        iso, clock = time.strftime("%Y-%m-%dT%H:%M:%SZ", stamp), time.strftime("%d %b %H:%M UTC", stamp)
    except (OverflowError, OSError, ValueError):
        iso = clock = ""
    word = "Tried" if tried else "Read"
    if when - now > SKEW:
        return Age(AHEAD.format(word=word), True, job, iso, clock)
    return Age(f"{word} {ago(now - when)}", now - when > OLD, job, iso, clock)


def _size(vm: Mapping[str, object]) -> str:
    cores, memory, disk = (_number(vm.get(key)) for key in ("vcpus", "maxmem", "maxdisk"))
    parts = [f"{int(cores)} cores"] if cores else []
    parts += [f"{model.fmt_gib(memory)} GiB memory"] if memory else []
    parts += [f"{model.fmt_gib(disk)} GiB disk"] if disk else []
    return " · ".join(parts)


def _signins(vm: Mapping[str, object], now: float, state: str) -> tuple[tuple[Signin, ...], str, bool]:
    if not vm.get("needs_ssh"):
        words = STOPPED_SIGNINS.format(state=state.lower()) if state != NOT_READ.capitalize() else NOT_READ
        return tuple(Signin(name, "off", words) for _, name in PROVIDERS), words, False
    try:
        cells = drawn.signins(vm, now)
        on = drawn.remote_control_state(vm, now) == RUNNING
    except (AttributeError, TypeError, ValueError, KeyError):
        return (), NOT_READ, False
    signins = []
    for part, name in PROVIDERS:
        text, style = cells[part]
        words = text[2:] if text[:2] in GLYPHS else text
        signins.append(Signin(name, MARKS.get(style, "off"), _text(words)))
    remote = cells["remote_control"][0]
    return tuple(signins), _text(remote[2:] if remote[:2] in GLYPHS else remote), on


def _state(vm: Mapping[str, object]) -> tuple[str, str]:
    state = _text(vm.get("state") or vm.get("status")).lower()
    if state == RUNNING:
        return "Running", "ok"
    if state == STOPPED:
        return "Stopped", ""
    return (state.capitalize() if state else NOT_READ.capitalize()), "warn"


def _machine(
    host: str, vm: Mapping[str, object], items: Sequence[tuple[str, Said]], now: float, age: Age, several: bool
) -> Machine:
    name = _text(vm.get("name"))
    linked = _linked(host, name)
    mine = [said for of, said in items if name and of == name]
    warnings = tuple(said for said in mine if said.level in WARNINGS)
    steps = tuple(said for said in mine if said.level not in WARNINGS)
    state, pill = _state(vm)
    signins, remote, on = _signins(vm, now, state)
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


def _group(
    host: str,
    entry: Mapping[str, object],
    now: float,
    several: bool,
    tried: bool = False,
    newest: str = "",
    kept: Sequence[Item] = (),
) -> Group:
    report = entry.get("report")
    report = report if isinstance(report, Mapping) else {}
    proxmox = report.get("proxmox")
    unread = tried or (isinstance(proxmox, Mapping) and bool(proxmox.get("unread")))
    age = _age(entry.get("read_at"), now, entry.get("read_job"), unread)
    listed = report.get("attention")
    items = [found for one in (listed if isinstance(listed, list) else []) if (found := _said(one)) is not None]
    if newest and age.job != newest:
        age = replace(age, missed=MISSED.format(newest=newest, host=_text(host), job=age.job or "unnamed"))
        items += [found for item in kept if (found := _said(item.line)) is not None and found not in items]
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
    return _told(str(item.line.get("level") or "problem"), item.line.get("text"), item.line.get("command"), item.kind)


def _of(host: str, item: Item) -> bool:
    return any(found.kind == item.kind for found in attention.documented({host: {"attention": [dict(item.line)]}}))


def fleet(answer: Mapping[str, object], now: float, listed: Sequence[Item] = ()) -> Fleet:
    """The fleet from the status operation's answer at now and the attention list's items not dismissed: each host's
    newest document, saying so where the newest read did not read the host, with that read's items of it; else the
    failed read's line where none succeeded; and the list's items of no document, but the failed read's own."""
    shown = [item for item in listed if item.dismissed_at is None]
    result = answer.get("result")
    if not isinstance(result, Mapping):
        message = _mapping(answer.get("error")).get("message")
        notices = [_noticed(item) for item in shown if not item.kind.startswith(DOCUMENTED)]
        return Fleet((*notices, Said("unread", UNASKED.format(said=_text(message) or "no answer"))), (), False)
    now = _number(result.get("now")) or now
    hosts, failed, newest = _mapping(result.get("hosts")), result.get("failed"), _text(result.get("read_job"))
    job = _text(failed.get("read_job")) if isinstance(failed, Mapping) else ""
    notices = [
        _noticed(item)
        for item in shown
        if not item.kind.startswith(DOCUMENTED)
        and not (item.kind.startswith(f"{attention.JOBS}.") and item.machine == job)
    ]
    documented = [item for item in shown if item.kind.startswith(DOCUMENTED)]
    several = len(hosts) > 1
    groups = [
        _group(
            str(host),
            _mapping(hosts[host]),
            now,
            several,
            newest=newest,
            kept=[item for item in documented if _of(str(host), item)],
        )
        for host in sorted(hosts)
    ]
    if isinstance(failed, Mapping):
        ended = _number(failed.get("ended_at"))
        when = "at a time it does not say" if ended is None else ago(now - ended)
        logs = _line("logs", job)
        notices.append(Said("problem", (FAILED if groups else TRIED).format(job=job, ago=when), logs, shown=logs))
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

    def shown(request: Request, name: str, code: int = 200, **said: object) -> Response:
        context = {"ceremony": "", **said}
        return request.app.state.templates.TemplateResponse(request, name, context, status_code=code)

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
        if not found.answered:
            return shown(request, "fleet.html", 503, title="Fleet", fleet=found)
        machines = [m for group in found.groups if group.host == host for m in group.machines if m.name == name]
        if len(machines) != 1:
            return PlainTextResponse("Not found.\n", 404)
        return shown(request, "machine.html", title=name, machine=machines[0])

    return [Route("/", whole, methods=["GET"]), Route("/vm/{host}/{name}", one, methods=["GET"])]
