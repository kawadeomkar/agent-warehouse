"""The fleet's screens, / and /vm/<host>/<name>: each host's machines from what the status operation answers, its read
jobs' newest documents with each one's age and each machine's figures at that read, and the attention list's items that
no document said, every value a machine or Proxmox supplied one line of plain text; each step's aw line the road of the
button that asks it, a deploy or a sign-in, posted as the session's caller; a machine's recent runs as logs lists them
to that caller, and its delete's form, /delete's own, in a dialog (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import secrets
import shlex
import time
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final, Protocol, cast

from claude_vm.control import names
from claude_vm.control.client import status as told
from claude_vm.control.job.status_read import DEADLINE_MOST, JOB_ID, PERIOD, REFRESH, SHOWN
from claude_vm.control.service import api, approvals, attention, inbox, schedule, setup
from claude_vm.control.service.page import shell
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import VERBS, Line
from claude_vm.status import model
from claude_vm.status.lines import NOT_GIVEN
from claude_vm.text import one_line
from claude_vm.tui import status as drawn

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.attention import Item
    from claude_vm.control.service.page.app import Page

STATUS: Final = SHOWN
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
HOST_UNREAD: Final = "No status read of {host} has landed yet: its machines show once one has."
UNASKED: Final = "The controller did not answer what its status reads found: {said}"
FAILED: Final = "The newest status read, job {job}, failed {ago}: what is shown is from the reads before it."
TRIED: Final = "The newest status read, job {job}, failed {ago} before any read landed."
MISSED: Final = "The newest status read, job {newest}, did not read {host}: what is shown is from job {job}."
UNSAID: Final = "Read at a time its document does not say"
AHEAD: Final = "{word} at a time to come, by this controller's clock"
STOPPED_SIGNINS: Final = "not read: it is {state}"
UNLOCK: Final = "unlock"
JSON: Final = "application/json"
SET_UP: Final = "{done} of {all} setup tasks done."
DEPLOY: Final = "deploy"
LOGIN: Final = "login"
DEPLOYED: Final = ("names", "host", "only", "tags", "check", "start")
SIGNINS: Final = {
    "claude": (names.START_SIGNIN, "Sign in to Claude"),
    "github": (names.RENEW_GITHUB, "Sign in to GitHub"),
    "tailscale": (names.START_TAILSCALE, "Sign in to Tailscale"),
}
UNHOSTED: Final = frozenset({"github", "tailscale"})
OFFERED: Final = (DEPLOY, REFRESH, names.DESTROY, *(method for method, _ in SIGNINS.values()))
APP: Final = "github_app"
GITHUB_AUTH: Final = "github_auth"
SIGNED: Final = ("signin", "request_id")
REFUSED: Final = "Not started: {said}"
RECENT: Final = 5
PROJECTS: Final = "github_projects"
# §16.11
FIRST: Final = "github.first"
UNGIVEN: Final = "github.ungiven"
FIRST_WORDS: Final = "Sign in to GitHub at Credentials"

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Posted = Callable[["Request", str], "int | None"]
Counted = frozenset[tuple[str, str]]
Read = tuple["Fleet", Mapping[str, object], frozenset[str], tuple[str, ...], api.Caller]


class Listed(Protocol):
    """The attention list, as the screens read it: its items now."""

    async def items(self) -> list[Item]: ...


@dataclass(frozen=True)
class Signin:
    """One provider's sign-in on a machine: its name, its mark (ok, need, bad or off), its words, and its key in
    SIGNINS."""

    name: str
    mark: str
    words: str
    key: str = ""


@dataclass(frozen=True)
class Age:
    """When a host's document was read: its words, whether it is old (OLD), its job, the time itself (at, ISO 8601, and
    clock, as a person reads it), where the newest read did not read the host, the line that says so, and whether it was
    read before the service started, said while the store is locked."""

    words: str
    old: bool
    job: str
    at: str = ""
    clock: str = ""
    missed: str = ""
    before: bool = False


@dataclass(frozen=True)
class Gauge:
    """A figure at the read as a meter draws it: its share of the whole, from 0 to 1, and its words."""

    share: float
    words: str


@dataclass(frozen=True)
class Road:
    """The page's road of an aw line: the method a button asks by it, its words, the form's hidden fields, every one
    the line's own, for a sign-in the machine's host and name, whose path the form posts to (a deploy posts to its
    operation's form), and the request's ID the form posts without a script."""

    method: str
    words: str
    fields: tuple[tuple[str, str], ...]
    host: str = ""
    name: str = ""
    request_id: str = field(default_factory=lambda: secrets.token_hex(16), compare=False)


@dataclass(frozen=True)
class Said:
    """A line said: its level, its text, the command that does it as said (shown), that command where held keeps it,
    else "" (command, the one given Copy); kind is the attention list's where it is that list's; a machine's line's
    road, where its command has one the caller may ask; and whether the Inbox counts it (counted)."""

    level: str
    text: str
    command: str = ""
    kind: str = ""
    shown: str = ""
    road: Road | None = None
    counted: bool = False


@dataclass(frozen=True)
class Act:
    """One item of a machine's menu: its words, its aw line, the road a button posts it by (None: Copy alone), the
    provider's key in SIGNINS where it signs the machine in, and whether it is a link to Credentials (FIRST)."""

    words: str
    line: str
    road: Road | None = None
    signs: str = ""
    first: bool = False


@dataclass(frozen=True)
class Machine:
    """A machine's card, every string one line: linked where its host and name hold to their patterns; its CPU and
    memory at the read where it runs, its time up and disk size where the read gave a finite number (None otherwise);
    its menu's items; when its document says it was made (its date, ISO 8601 and words, "" where not said); its own
    list of repositories (None: the fleet's); and whether the caller may ask its destroy."""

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
    cpu: Gauge | None = None
    memory: Gauge | None = None
    uptime: float | None = None
    disk: float | None = None
    menu: tuple[Act, ...] = ()
    created: str = ""
    created_at: str = ""
    repos: tuple[str, ...] | None = None
    destroys: bool = False

    @property
    def up(self) -> str:
        """How long it has run, as status says it; "" where not read."""
        return model.uptime_said(self.uptime)

    @property
    def disk_size(self) -> str:
        """Its disk's size, the only disk figure a read keeps; "" where not read."""
        return f"{model.fmt_gib(self.disk)} GiB" if self.disk else ""

    @property
    def deletable(self) -> bool:
        """Whether the delete screen is linked: a VM, never an adopted machine, linked and named with no comma."""
        return self.linked and not self.adopted and "," not in self.name

    @property
    def signing(self) -> Mapping[str, Act]:
        """The items of its menu that sign it in, by the provider's key in SIGNINS: a button where the caller is
        offered its method, GitHub's line to copy where only a terminal can make its first login."""
        return {act.signs: act for act in self.menu if act.signs}

    @property
    def said(self) -> tuple[Said, ...]:
        """Its warnings, then its steps: its next steps as its page lists them."""
        return (*self.warnings, *self.steps)

    @property
    def lead(self) -> Said | None:
        """The next step its page's bar on a phone offers: the first with a road, else the first with a command to
        copy; None where none has either."""
        said = self.said
        return next((one for one in said if one.road), None) or next((one for one in said if one.command), None)


@dataclass(frozen=True)
class Group:
    """A host's machines from its newest document, its age, and the lines of the host that are of no machine."""

    host: str
    age: Age
    machines: tuple[Machine, ...]
    lines: tuple[Said, ...]


@dataclass(frozen=True)
class Need:
    """What a machine of the fleet needs, said by its document: the machine's host and name, whether they are linked,
    and the line said, with its road."""

    host: str
    name: str
    linked: bool
    said: Said


@dataclass(frozen=True)
class Fleet:
    """The fleet as the screens draw it: the page's notices, then each host's group; answered, whether status did."""

    notices: tuple[Said, ...]
    groups: tuple[Group, ...]
    answered: bool = True

    @property
    def needs(self) -> tuple[Need, ...]:
        """What the fleet's machines need, of what the Inbox counts alone: their problems first, then their steps."""
        machines = [m for group in self.groups for m in group.machines]
        found = [(m, said) for m in machines for said in m.warnings] + [(m, said) for m in machines for said in m.steps]
        return tuple(Need(m.host, m.name, m.linked, said) for m, said in found if said.counted)

    @property
    def newest(self) -> Age | None:
        """The age of the newest document of its groups that says when it was read; None where none does."""
        return max((group.age for group in self.groups if group.age.at), key=lambda age: age.at, default=None)

    @property
    def machines(self) -> int:
        """How many machines its groups hold."""
        return sum(len(group.machines) for group in self.groups)

    def scoped(self, host: str) -> Fleet:
        """The fleet held to host, one of the fleet's hosts (a known host's scope): its group alone, or, where no read
        of it has landed, no group and a line that says so; itself where host is ""."""
        if not host or not self.answered:
            return self
        held = tuple(group for group in self.groups if group.host == host)
        unread = () if held else (Said("todo", HOST_UNREAD.format(host=_text(host))),)
        return replace(self, notices=(*self.notices, *unread), groups=held)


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


def road(command: object, host: str, offered: frozenset[str], twins: frozenset[str] = frozenset()) -> Road | None:
    """The page's road of command, a line held() keeps, for a machine on host, where the caller is offered its method: a
    deploy giving only DEPLOYED's values, its fields those values; a login of one VM with --only, the sign-in SIGNINS
    gives that provider, on host, never with a --host the controller's login refuses (UNHOSTED's providers) and never
    for one of those providers where two hosts hold the name (twins), which a line with no host cannot tell apart; None
    for any other line, which Copy alone gives."""
    from claude_vm.cli import parse

    said = held(command)
    if not said:
        return None
    read = parse.read(shlex.split(said)[1:])
    values = {key: value for key, value in read.values.items() if value not in (None, False, "", [], ())}
    named = values.get("names")
    names_given = [str(one) for one in named] if isinstance(named, (list, tuple)) else []
    if read.verb == DEPLOY and DEPLOY in offered and set(values) <= set(DEPLOYED):
        return _deployed(values)
    only, at = values.get("only"), values.get(printer.HOST, host)
    if read.verb != LOGIN or set(values) - {"names", "only", printer.HOST} or len(names_given) != 1:
        return None
    if not isinstance(only, str) or only not in SIGNINS or SIGNINS[only][0] not in offered:
        return None
    if only in UNHOSTED and (printer.HOST in values or names_given[0] in twins):
        return None
    if not isinstance(at, str) or at != host or not _linked(at, names_given[0]):
        return None
    return Road(SIGNINS[only][0], SIGNINS[only][1], (("signin", only),), at, names_given[0])


def _deployed(values: Mapping[str, object]) -> Road:
    """The road of a deploy of values, DEPLOYED's alone: those values as the deploy form's fields."""
    named = values.get("names")
    given = [str(one) for one in named] if isinstance(named, (list, tuple)) else []
    fields = [("names", "\n".join(given))] if given else []
    fields += [(key, str(values[key])) for key in ("host", "only", "tags") if values.get(key)]
    fields += [(key, "on") for key in ("check", "start") if values.get(key) is True]
    return Road(DEPLOY, _words(values), tuple(fields))


def _words(values: Mapping[str, object]) -> str:
    if values.get("start") is True:
        return "Start"
    if values.get("check") is True:
        return "Dry run"
    if values.get("tags") == "claude_code":
        return "Restart Remote Control"
    if values.get("only") == "configure" or "tags" in values:
        return "Configure again"
    return "Deploy"


def _menu(
    host: str, name: str, running: bool, adopted: bool, several: bool, offered: frozenset[str], twin: bool = False
) -> tuple[Act, ...]:
    """The items of a machine's menu the caller is offered, each line the printer's of the values its road posts: its
    sign-ins, but GitHub's and Tailscale's where two hosts hold its name (twin), as their lines name no host; the
    deploys that set it up again, while it runs; its start, while a VM of the fleet's is stopped; its editor's line.
    GitHub's sign-in is a link to Credentials where the caller is offered FIRST, the key holder keeping no login."""
    flag = host if several else ""
    made: list[tuple[str, dict[str, object], str]] = []
    if running:
        made += [
            (LOGIN, {"names": [name], "only": one}, "" if one in UNHOSTED else flag)
            for one, (method, _) in SIGNINS.items()
            if (method in offered or (one == "github" and FIRST in offered)) and not (twin and one in UNHOSTED)
        ]
        if DEPLOY in offered:
            made += [(DEPLOY, {"names": [name], "only": "configure"}, flag)]
            made += [(DEPLOY, {"names": [name], "tags": "claude_code"}, flag)]
            made += [(DEPLOY, {"names": [name], "check": True}, flag)]
    elif not adopted and DEPLOY in offered:
        made += [(DEPLOY, {"names": [name], "start": True}, flag)]
    acts = []
    for verb, values, given in made:
        try:
            line = printer.line(verb, values, refused=False, host_flag=given)
        except ValueError:
            continue
        if verb == DEPLOY:
            found = _deployed({**values, **({printer.HOST: given} if given else {})})
            acts.append(Act(found.words, line, found))
            continue
        only = str(values["only"])
        method, words = SIGNINS[only]
        if method not in offered:
            acts.append(Act(FIRST_WORDS, line, None, only, first=True))
            continue
        acts.append(Act(words, line, Road(method, words, (("signin", only),), host, name), only))
    code = _line("code", name, flag)
    return (*acts, *([Act("Open on your computer", code)] if code else []))


def fleet_path(host: object) -> str:
    """The page's path of the fleet, / for every host (None or ""), /?host=<host> for one host's, the host held to its
    pattern; refused with ValueError otherwise."""
    if host is None or host == "":
        return "/"
    if not isinstance(host, str) or not patterns.full("current_host", host):
        raise ValueError("the fleet's scope is named by a host's name")
    return "/?" + urllib.parse.urlencode({"host": host})


def scope(asked: object, hosts: Sequence[str] | None) -> str:
    """The host a request's ?host= names where it is one of the fleet's hosts; "" for any other value."""
    if not isinstance(asked, str) or not patterns.full("current_host", asked) or not hosts:
        return ""
    return asked if asked in hosts else ""


def _told(level: str, text: object, command: object = "", kind: str = "") -> Said:
    shown = one_line(command, LINE_MOST) if isinstance(command, str) else ""
    return Said(level, _text(text), held(shown), kind, shown)


def path(host: object, name: object) -> str:
    """The page's path of a machine's screen, /vm/<host>/<name>, each held to its pattern and made one segment; refused
    with ValueError otherwise."""
    if not isinstance(host, str) or not isinstance(name, str) or not _linked(host, name):
        raise ValueError("a machine's screen is named by a host's name and a VM's")
    return f"/vm/{urllib.parse.quote(host, safe='')}/{urllib.parse.quote(name, safe='')}"


def delete_path(name: object, host: object) -> str:
    """The page's path of the delete screen for one machine, /delete?names=<name>&host=<host>, the name held to its
    pattern with no comma and the host to its own; refused with ValueError otherwise."""
    if not isinstance(host, str) or not isinstance(name, str) or "," in name or not _linked(host, name):
        raise ValueError("a delete screen is named by a host's name and a VM's")
    return "/delete?" + urllib.parse.urlencode({"names": name, "host": host})


def _linked(host: str, name: str) -> bool:
    return patterns.full("current_host", host) and patterns.full("vm_name", name)


def _number(value: object) -> float | None:
    return float(cast("float", value)) if told.number(value) else None


def _text(value: object, most: int = FIELD_MOST) -> str:
    return one_line(value, most) if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def _said(host: str, one: object, counted: Counted) -> tuple[str, Said] | None:
    if not isinstance(one, Mapping) or one.get("level") not in LEVELS or not isinstance(one.get("text"), str):
        return None
    listed = attention.documented({host: {"attention": [dict(one)]}})
    said = _told(str(one["level"]), one["text"], one.get("command"))
    return _text(one.get("vm")), replace(said, counted=any((item.kind, item.machine) in counted for item in listed))


def _line(verb: str, value: str, host: str = "") -> str:
    words = VERBS[verb].words
    if words is None or words.pattern is None or not patterns.full(words.pattern, value):
        return ""
    try:
        return printer.as_aw(Line(verb, {words.field: value}, host))
    except ValueError:
        return ""


def _age(at: object, now: float, job: object, tried: bool, started: float | None = None) -> Age:
    when, job = _number(at), _text(job)
    if when is None:
        return Age(UNSAID, True, job)
    before = started is not None and when < started
    try:
        stamp = time.gmtime(when)
        iso, clock = time.strftime("%Y-%m-%dT%H:%M:%SZ", stamp), time.strftime("%d %b %H:%M UTC", stamp)
    except (OverflowError, OSError, ValueError):
        iso = clock = ""
    word = "Tried" if tried else "Read"
    if when - now > SKEW:
        return Age(AHEAD.format(word=word), True, job, iso, clock, before=before)
    return Age(f"{word} {told.ago(now - when)}", now - when > OLD, job, iso, clock, before=before)


def _size(vm: Mapping[str, object]) -> str:
    cores, memory, disk = (_number(vm.get(key)) for key in ("vcpus", "maxmem", "maxdisk"))
    parts = [f"{int(cores)} cores"] if cores else []
    parts += [f"{model.fmt_gib(memory)} GiB memory"] if memory else []
    parts += [f"{model.fmt_gib(disk)} GiB disk"] if disk else []
    return " · ".join(parts)


def _signins(vm: Mapping[str, object], now: float, state: str) -> tuple[tuple[Signin, ...], str, bool]:
    if not vm.get("needs_ssh"):
        words = STOPPED_SIGNINS.format(state=state.lower()) if state != NOT_READ.capitalize() else NOT_READ
        return tuple(Signin(name, "off", words, part) for part, name in PROVIDERS), words, False
    try:
        cells = drawn.signins(vm, now)
        on = drawn.remote_control_state(vm, now) == RUNNING
    except (AttributeError, TypeError, ValueError, KeyError):
        return (), NOT_READ, False
    signins = []
    for part, name in PROVIDERS:
        text, style = cells[part]
        words = NOT_GIVEN if part == "github" and drawn.not_given(vm) else text[2:] if text[:2] in GLYPHS else text
        signins.append(Signin(name, MARKS.get(style, "off"), _text(words), part))
    remote = cells["remote_control"][0]
    return tuple(signins), _text(remote[2:] if remote[:2] in GLYPHS else remote), on


def _state(vm: Mapping[str, object]) -> tuple[str, str]:
    state = _text(vm.get("state") or vm.get("status")).lower()
    if state == RUNNING:
        return "Running", "ok"
    if state == STOPPED:
        return "Stopped", ""
    return (state.capitalize() if state else NOT_READ.capitalize()), "warn"


def _created(vm: Mapping[str, object], now: float) -> tuple[str, str]:
    """When a VM's document says it was made, as a date and how long before now, and as ISO 8601; ("", "") where it
    says no finite time past, or where its own reader found the time the template's, saying no age."""
    when = _number(vm.get("created"))
    if when is None or when <= 0 or vm.get("created_ago") == "":
        return "", ""
    try:
        stamp = time.gmtime(when)
        day, iso = time.strftime("%d %b %Y", stamp), time.strftime("%Y-%m-%dT%H:%M:%SZ", stamp)
    except (OverflowError, OSError, ValueError):
        return "", ""
    return f"{day}, {told.ago(now - when)}", iso


def _repos(vm: Mapping[str, object]) -> tuple[str, ...] | None:
    """A VM's own list of repositories as its document says it, each one line; None where it has none of its own."""
    own = vm.get("own_repos")
    if not isinstance(own, list):
        return None
    return tuple(found for one in own if isinstance(one, str) and (found := _text(one)))


def _gauge(used: float | None, whole: float | None, words: str) -> Gauge | None:
    if used is None or whole is None or whole <= 0:
        return None
    return Gauge(min(max(used / whole, 0.0), 1.0), words)


def _figures(vm: Mapping[str, object], running: bool) -> tuple[Gauge | None, Gauge | None, float | None]:
    """A machine's CPU and memory at the read and its time up, each where it runs and the read gave a number."""
    if not running:
        return None, None, None
    cpu, memory, most = _number(vm.get("cpu")), _number(vm.get("mem")), _number(vm.get("maxmem"))
    uptime = _number(vm.get("uptime"))
    share = f"{round(100 * min(max(cpu, 0.0), 1.0))}%" if cpu is not None else ""
    used = f"{model.fmt_gib(memory)} / {model.fmt_gib(most)} GiB" if memory is not None and most else ""
    return _gauge(cpu, 1.0, share), _gauge(memory, most, used), uptime if uptime else None


def _machine(
    host: str,
    vm: Mapping[str, object],
    items: Sequence[tuple[str, Said]],
    now: float,
    age: Age,
    several: bool,
    offered: frozenset[str] = frozenset(),
    twins: frozenset[str] = frozenset(),
) -> Machine:
    name = _text(vm.get("name"))
    linked = _linked(host, name)
    mine = [
        replace(said, road=road(said.command, host, offered, twins) if linked else None)
        for of, said in items
        if name and of == name
    ]
    warnings = tuple(said for said in mine if said.level in WARNINGS)
    steps = tuple(said for said in mine if said.level not in WARNINGS)
    state, pill = _state(vm)
    signins, remote, on = _signins(vm, now, state)
    vmid = _number(vm.get("vmid"))
    running, adopted = state == "Running", vm.get("kind") == MACHINE
    given = offered | {names.RENEW_GITHUB} if UNGIVEN in offered and drawn.not_given(vm) else offered
    menu = _menu(host, name, running, adopted, several, given, name in twins) if linked else ()
    cpu, memory, uptime = _figures(vm, running)
    created, created_at = _created(vm, now)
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
        cpu=cpu,
        memory=memory,
        uptime=uptime,
        disk=_number(vm.get("maxdisk")) or None,
        menu=menu,
        created=created,
        created_at=created_at,
        repos=_repos(vm),
        destroys=names.DESTROY in offered,
    )


def _group(
    host: str,
    entry: Mapping[str, object],
    now: float,
    several: bool,
    tried: bool = False,
    newest: str = "",
    kept: Sequence[Item] = (),
    started: float | None = None,
    offered: frozenset[str] = frozenset(),
    twins: frozenset[str] = frozenset(),
    counted: Counted = frozenset(),
) -> Group:
    report = entry.get("report")
    report = report if isinstance(report, Mapping) else {}
    proxmox = report.get("proxmox")
    unread = tried or (isinstance(proxmox, Mapping) and bool(proxmox.get("unread")))
    age = _age(entry.get("read_at"), now, entry.get("read_job"), unread, started)
    listed = report.get("attention")
    said = (_said(host, one, counted) for one in (listed if isinstance(listed, list) else []))
    items = [found for found in said if found is not None]
    if newest and age.job != newest:
        age = replace(age, missed=MISSED.format(newest=newest, host=_text(host), job=age.job or "unnamed"))
        missed = [_said(host, item.line, counted) for item in kept]
        items += [found for found in missed if found is not None and found not in items]
    vms = report.get("vms")
    machines = tuple(
        _machine(host, vm, items, now, age, several, offered, twins)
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


def _twins(hosts: Mapping[str, object]) -> frozenset[str]:
    """The machines' names two or more of hosts' documents hold."""
    seen: dict[str, int] = {}
    for entry in hosts.values():
        report = _mapping(_mapping(entry).get("report")) or _mapping(entry)
        vms = report.get("vms")
        held = {_text(vm.get("name")) for vm in (vms if isinstance(vms, list) else []) if isinstance(vm, Mapping)}
        for name in held - {""}:
            seen[name] = seen.get(name, 0) + 1
    return frozenset(name for name, count in seen.items() if count > 1)


def _of(host: str, item: Item) -> bool:
    return any(found.kind == item.kind for found in attention.documented({host: {"attention": [dict(item.line)]}}))


def fleet(
    answer: Mapping[str, object],
    now: float,
    listed: Sequence[Item] = (),
    started: float | None = None,
    *,
    offered: frozenset[str] = frozenset(),
    several: bool = False,
) -> Fleet:
    """The fleet from the status answer at now and the attention list's items not dismissed: each host's newest
    document, saying where the newest read missed it, with that read's items; else the failed read's line; and the
    list's items of no document, but the failed read's own. Each document read before started says so; offered gives
    the lines their roads and menus; several, the fleet's own hosts being two or more, read or not, has every line
    name its host, as the answer's own two hosts do."""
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
    counted = frozenset((item.kind, item.machine) for item in documented if inbox.needs(item.line))
    several = several or len(hosts) > 1
    twins = _twins(hosts)
    groups = [
        _group(
            str(host),
            _mapping(hosts[host]),
            now,
            several,
            newest=newest,
            kept=[item for item in documented if _of(str(host), item)],
            started=started,
            offered=offered,
            twins=twins,
            counted=counted,
        )
        for host in sorted(hosts)
    ]
    if isinstance(failed, Mapping):
        ended = _number(failed.get("ended_at"))
        when = "at a time it does not say" if ended is None else told.ago(now - ended)
        logs = _line("logs", job)
        notices.append(Said("problem", (FAILED if groups else TRIED).format(job=job, ago=when), logs, shown=logs))
        tried: Mapping[str, object] = {} if groups else _mapping(failed.get("hosts"))
        groups += [
            _group(
                str(host),
                {"read_job": job, "read_at": ended, "report": tried[host]},
                now,
                several or len(tried) > 1,
                True,
                started=started,
                offered=offered,
                twins=_twins(tried),
            )
            for host in sorted(tried)
        ]
    elif not groups:
        notices.append(Said("todo", NONE_READ))
    return Fleet(tuple(notices), tuple(groups))


def set_up(answer: Mapping[str, object]) -> str:
    """The fleet's line on the first run's tasks, from what setup.tasks answers: how many are done while one that may
    not be left is not; else ""."""
    result = answer.get("result")
    tasks = result.get("tasks") if isinstance(result, Mapping) else None
    if not isinstance(result, Mapping) or result.get("done") is not False or not isinstance(tasks, list):
        return ""
    done = sum(isinstance(one, Mapping) and one.get("status") == setup.Status.COMPLETED for one in tasks)
    return SET_UP.format(done=done, all=len(tasks))


def offers(caller: api.Caller) -> frozenset[str]:
    """The methods of OFFERED caller may ask now (shell.may): no button is drawn for any other."""
    return frozenset(method for method in OFFERED if shell.may(caller, method))


async def offered_to(page: Page, caller: api.Caller) -> frozenset[str]:
    """What caller is offered: in place of GitHub's renewal, UNGIVEN, not a method, where the settings hand its login
    to no machine, which offers it to a VM an agent made alone, whose mints wait for it (_machine); and FIRST, none
    either, where the key holder keeps no GitHub login or only one GitHub refused, which a renewal cannot deliver
    (main.renews): it leads to Credentials, where the controller is signed in."""
    from claude_vm.control.service.settings import SHOWN as SETTINGS

    offered = offers(caller)
    if names.RENEW_GITHUB in offered and shell.may(caller, SETTINGS):
        if _unhanded(await page.api.dispatch(api.Request(SETTINGS, {}), caller)):
            offered = (offered - {names.RENEW_GITHUB}) | {UNGIVEN}
    if names.RENEW_GITHUB in offered and await _unkept(page):
        offered = (offered - {names.RENEW_GITHUB}) | {FIRST}
    return offered


async def _unkept(page: Page) -> bool:
    """Whether the key holder says it keeps no GitHub login, or one GitHub refused (live check F1: a delivery of it
    fails REFUSED); False where what it keeps cannot be read, as main.renews keeps the renewal then."""
    from claude_vm.control.keys.store import GITHUB_LOGIN

    if page.held is None:
        return False
    try:
        held = await page.held()
    except Exception as error:
        if page.fault is not None:
            page.fault(names.RENEW_GITHUB, error)
        return False
    return held is not None and (GITHUB_LOGIN not in held.kept or GITHUB_LOGIN in held.refused)


def _unhanded(answer: Mapping[str, object]) -> bool:
    """Whether the settings the controller keeps say GitHub's login is handed to no machine: the App's opt-in on, or
    github_auth off, where aw login --only github gives nothing."""
    held = _mapping(_mapping(answer.get("result")).get("settings"))
    return held.get(APP) is True or held.get(GITHUB_AUTH) is False


def _job(answer: Mapping[str, object]) -> str:
    result = _mapping(answer.get("result"))
    for key in (JOB_ID, "id"):
        found = result.get(key)
        if isinstance(found, str) and patterns.full("job_id", found):
            return found
    return ""


def routes(page: Page, caller_of: Caller, posted: Posted, clock: Callable[[], float]) -> list[Route]:
    """The screens' routes, each served only to a session's caller and reading the fleet through the API's one dispatch
    of status, as that caller, and a machine's recent runs by logs' filter of its name and host where the caller may
    ask it; a sign-in of one machine and a status read now, each a form posted with the exact Origin and its exact
    fields, asked through the same dispatch."""
    from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service import listing
    from claude_vm.control.service.page import deleting, fleetwide, runs
    from claude_vm.control.service.page.app import FORM, form, render

    started = clock()

    def refused(status: int) -> Response:
        return PlainTextResponse("Not admitted.\n" if status in (401, 403) else "Refused.\n", status)

    async def read(request: Request, locked: bool = False) -> Read | Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        answer = await page.api.dispatch(api.Request(STATUS, {}), caller)
        listed = await page.attention.items() if page.attention is not None else []
        offered = await offered_to(page, caller)
        hosts = tuple((None if page.hosts is None else await page.hosts()) or ())
        at = started if locked else None
        seen = fleet(answer, clock(), listed, at, offered=offered, several=len(hosts) > 1)
        return seen, answer, offered, hosts, caller

    async def sealed() -> bool:
        if page.passkeys is None:
            return False
        try:
            return await page.passkeys.sealed()
        except Exception:
            return False

    async def left(request: Request) -> str:
        caller = await caller_of(request)
        answer = {} if caller is None else await page.api.dispatch(api.Request(setup.TASKS, {}), caller)
        return set_up(answer)

    async def shown(request: Request, name: str, code: int = 200, **said: object) -> Response:
        return await render(request, name, {"ceremony": "", **said}, active="fleet", code=code)

    async def whole(request: Request) -> Response:
        locked = await sealed()
        found = await read(request, locked)
        if not isinstance(found, tuple):
            return found
        seen, answer, offered, hosts, _ = found
        seen = seen.scoped(scope(request.query_params.get("host"), hosts))
        rooms, _ = fleetwide.hosts(answer, clock())
        held = {group.host for group in seen.groups}
        said = {
            "title": "Fleet",
            "fleet": seen,
            "locked": locked,
            "left": await left(request),
            "rooms": tuple(room for room in rooms if room.name in held and room.read),
            "refresh": REFRESH in offered,
        }
        return await shown(request, "fleet.html", ceremony=UNLOCK if locked else "", **said)

    async def machine(request: Request, code: int = 200, said: str = "") -> Response:
        host, name = request.path_params["host"], request.path_params["name"]
        found = await read(request)
        if not isinstance(found, tuple):
            return found
        seen, caller = found[0], found[4]
        if not seen.answered:
            unread = {"fleet": seen, "locked": False, "left": "", "rooms": (), "refresh": False}
            return await shown(request, "fleet.html", 503, title="Fleet", **unread)
        machines = [m for group in seen.groups if group.host == host for m in group.machines if m.name == name]
        if len(machines) != 1:
            return PlainTextResponse("Not found.\n", 404)
        one = machines[0]
        recent: list[runs.Run] = []
        unlisted = ""
        if shell.may(caller, listing.LOGS):
            asked = {listing.MACHINE: name, listing.HOST: host}
            recent, unlisted = runs.listed(await page.api.dispatch(api.Request(listing.LOGS, asked), caller), clock())
        delete = deleting.asking(seen, (name,), host) if one.deletable and one.destroys else None
        drawn = {
            "title": name,
            "machine": one,
            "said": said,
            "recent": recent[:RECENT],
            "listed": shell.may(caller, listing.LOGS),
            "unlisted": unlisted,
            "delete": delete if delete is not None and delete.going and not delete.problems else None,
            "projects": PROJECTS,
        }
        ceremony = "delete" if drawn["delete"] is not None else ""
        return await shown(request, "machine.html", code, ceremony=ceremony, **drawn)

    async def one(request: Request) -> Response:
        host, name = request.path_params["host"], request.path_params["name"]
        if not patterns.full("current_host", host) or not patterns.full("vm_name", name):
            return PlainTextResponse("Not found.\n", 404)
        return await machine(request)

    async def signed(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        host, name = request.path_params["host"], request.path_params["name"]
        if not patterns.full("current_host", host) or not patterns.full("vm_name", name):
            return PlainTextResponse("Not found.\n", 404)
        given = form(await request.body(), SIGNED)
        if given is None or given["signin"] not in SIGNINS or not approvals._ID.fullmatch(given["request_id"]):
            return refused(400)
        method = SIGNINS[given["signin"]][0]
        asked: dict[str, object] = {"request_id": given["request_id"]}
        if method == names.START_SIGNIN:
            asked |= {MACHINE: name, printer.HOST: host}
        elif method == names.START_TAILSCALE:
            asked |= {MACHINE: name}
        else:
            asked |= {"deliver": True, "names": name}
        answer = await page.api.dispatch(api.Request(method, asked), caller)
        return await went(request, answer, lambda said: machine(request, 422, said))

    async def went(
        request: Request, answer: Mapping[str, object], otherwise: Callable[[str], Awaitable[Response]]
    ) -> Response:
        scripted = request.headers.get("accept") == JSON
        job = _job(answer)
        if job:
            go = runs.path(job)
            return JSONResponse({"go": go}) if scripted else RedirectResponse(go, 303)
        error = _mapping(answer.get("error"))
        said = REFUSED.format(said=_text(error.get("message"), LINE_MOST) or "no answer")
        return JSONResponse({"said": said}, 422) if scripted else await otherwise(said)

    async def refreshed(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        if await request.body():
            return refused(400)
        answer = await page.api.dispatch(api.Request(REFRESH, {}), caller)
        job = _job(answer)
        return RedirectResponse(runs.path(job) if job else "/", 303)

    return [
        Route("/", whole, methods=["GET"]),
        Route("/refresh", refreshed, methods=["POST"]),
        Route("/vm/{host}/{name}", one, methods=["GET"]),
        Route("/vm/{host}/{name}", signed, methods=["POST"]),
    ]
