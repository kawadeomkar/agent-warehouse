"""The screens of a new VM and of the runs, /new, /runs and /runs/<id>: the deploy form, its name as the command line
takes it, each host's room and names at their read, a size, the repositories ticked from the fleet's list, held by the
deploy's own validate_only and answered 303 to its run's screen; the jobs the caller may follow, as logs lists them; and
one run, its steps drawn from logs' events and again by the script from its stream, by one rule, with its sign-ins and
a Ready card at a good end (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import dataclasses
import functools
import io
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
from claude_vm.control.service import api, approvals, capacity, jobs, listing, titles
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
FIELDS: Final = ("name", "host", "size", "cores", "memory", "disk", "repos")
SIZED: Final = ("cores", "memory", "disk")
TAKEN: Final = (*FIELDS, "signin", "request_id")
SIZE: Final = "size"
SETTINGS: Final = "settings"
CUSTOM: Final = "custom"
# §16.11
PRESETS: Final = {
    SETTINGS: ("The host's settings", None),
    "medium": ("4 cores · 8 GiB · 64 GiB", ("4", "8G", "64G")),
    "large": ("8 cores · 16 GiB · 128 GiB", ("8", "16G", "128G")),
    CUSTOM: ("Custom", None),
}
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
    "repos": "Comma-separated. Empty: the default, github_projects' names, or every repository where it names none.",
    "size": "An existing VM keeps its own size: it is never resized.",
}
ACCOUNT: Final = "github_username"
SEVERAL: Final = "One VM's name: New VM makes one VM at a time."
STAGED: Final = (
    "{name} is a stage of deploy as well, so {line} at a terminal asks which was meant: give the VM another name."
)
PROJECTS: Final = "github_projects"
HELD_SIZE: Final = "its own size"
DEFAULT_ALL: Final = "every repository of the account"
DEFAULT_NAMED: Final = "github_projects' {count}"
HYPHENED: Final = "Made as {name}, as Proxmox takes no _ in a VM's name."
FREE: Final = "No VM named {name} on {host} by its newest read: Create makes it."
THERE: Final = "{name} is on {host} by its newest read: Create configures it and keeps its own size."
ROOM: Final = "{free} of {threads} CPU threads free · {memory} of {total} GiB memory free"
UNROOMED: Final = "Its CPU and memory were not read"
READ: Final = "read {ago}"
TOO_LARGE: Final = (
    "No VM of this size can be made on {host}: its node {node} has {threads} CPU threads and {memory} GiB of memory"
    " in all, whatever is free."
)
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
TEXT_MOST: Final = 400
DECLARED: Final = "run.declared"
STAGE: Final = "stage"
END: Final = "end"
ENDED: Final = frozenset({"done", "bad", "skip"})
UNRUN: Final = "not run"
SKIPPED: Final = "skipped"
# test: tests/unit/test_control_runs.py::test_a_step_s_time_is_its_events_and_a_run_cancelled_unstarted_says_so
LONGEST: Final = 10**9

REFUSE: Final = "/refuse"
METHODS: Final = {"cancel": jobs.CANCEL, "start": names.START_SIGNIN, "complete": names.COMPLETE_SIGNIN}

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Held = frozenset[str] | None
Posted = Callable[["Request", str], int | None]


@dataclass(frozen=True)
class Place:
    """A host as New VM's card draws it: its name, its room's words at its newest read ("" where none was read) and
    that read's age."""

    host: str
    room: str = ""
    age: str = ""


@dataclass(frozen=True)
class Named:
    """The name field as the command line's habit takes it (habits.names): the names the deploy is asked for, what is
    said of a _ taken as -, and why it is refused where it came to no one VM a terminal would take whole."""

    names: tuple[str, ...]
    said: str = ""
    refused: str = ""

    @property
    def one(self) -> bool:
        return not self.refused


@dataclass(frozen=True)
class Form:
    """The deploy form as drawn: each field's text, the hosts to choose from with their room, each refused field's
    words, what is said of the whole and of the name, the command it makes, its request's ID, whether a sign-in
    follows, the approval it waits for, the stages its run declares, the kind that lists the repositories, a list's job
    running to follow, that kind's words where the fleet names no GitHub account, the setting that names one, whether
    the host holds the VM already, the sign-in's own line and github_projects' names."""

    values: Mapping[str, str]
    hosts: tuple[str, ...]
    refused: Mapping[str, str] = field(default_factory=dict[str, str])
    said: tuple[str, ...] = ()
    line: str = ""
    request: str = ""
    signin: bool = True
    approval: str = ""
    hints: Mapping[str, str] = field(default_factory=lambda: dict(HINTS))
    places: tuple[Place, ...] = ()
    named: str = ""
    plan: tuple[str, ...] = ()
    listing: str = ""
    following: str = ""
    unnamed: str = ""
    account: str = ACCOUNT
    held: bool = False
    login: str = ""
    projects: tuple[str, ...] = ()
    presets: Mapping[str, tuple[str, tuple[str, str, str] | None]] = field(default_factory=lambda: dict(PRESETS))

    @property
    def summary(self) -> str:
        """What the form makes as the phone's card says it before any change: its size, its repositories and whether
        it signs in to Claude."""
        size = self.values.get(SIZE) or CUSTOM
        words = PRESETS[size][0] if size in PRESETS and size != CUSTOM else ""
        if not words:
            given = [self.values.get(name, "") for name in SIZED]
            words = " · ".join(value for value in given if value) or PRESETS[SETTINGS][0]
        repos = [name for name in self.values.get("repos", "").split(",") if name.strip()]
        listed = counted(len(repos)) if repos else f"the default, {self.default}"
        return " · ".join(
            (HELD_SIZE if self.held else words, listed, *(("signs in to Claude",) if self.signin else ()))
        )

    @property
    def default(self) -> str:
        """What a deploy with no --repos clones: github_projects' names, or every repository where it names none."""
        return DEFAULT_NAMED.format(count=counted(len(self.projects))) if self.projects else DEFAULT_ALL


def counted(count: int) -> str:
    return f"{count} {'repository' if count == 1 else 'repositories'}"


@dataclass(frozen=True)
class Run:
    """A run as listed or drawn: its ID, whether it has a screen, its kind's words and the machines it names, its
    command, the device that asked, when it began, its state, its state's words and pill, whether it may still be
    cancelled, a verb's host and machines as logs says them (none for another kind), and the seconds since it began
    (None: not said), which runs.js counts on from."""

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
    age: int | None = None


@dataclass(frozen=True)
class Step:
    """A stage of a run as its steps draw it: its key and label, as run.declared lists it; its mark, todo, now, done,
    bad or skip, as its stage events say; the whole seconds it took, None while it runs or where a time is not a
    finite number, so that no wrong time is drawn; and a skip's words, SKIPPED or UNRUN, "" for another mark."""

    key: str
    label: str
    mark: str
    seconds: int | None
    note: str = ""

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
    note: str = ""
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


def refuse_path(approval: object) -> str:
    """The page's path an approval's Refuse posts to, /approvals/<id>/refuse, the ID held to an approval's; refused
    with ValueError otherwise."""
    return f"{approval_path(approval)}{REFUSE}"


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


def named(text: str) -> Named:
    """The name field's text as the command line takes a deploy's words (habits.names: split at commas, _ taken as -),
    once the words' pattern holds it; as typed where it does not, or the habit refuses it, so that the operation's own
    check refuses it by its pattern; refused where it is a stage of deploy, which aw deploy with no terminal refuses."""
    from claude_vm.cli import habits
    from claude_vm.cli.parse import Refused as Unparsed

    words = VERBS[DEPLOY].words
    if words is None or words.pattern is None or not patterns.full(words.pattern, text):
        return Named((text,))
    try:
        values, said = habits.names(VERBS[DEPLOY], {words.field: text})
    except Unparsed:
        return Named((text,))
    taken = values.get(words.field)
    found = tuple(str(name) for name in taken) if isinstance(taken, list) else ()
    if len(found) != 1:
        return Named((text,), refused=SEVERAL)
    try:
        habits.stage(VERBS[DEPLOY], dict(values), None, io.StringIO())
    except Unparsed:
        return Named(found, refused=stage_named(found[0]))
    return Named(found, HYPHENED.format(name=found[0]) if said else "")


def sized(given: Mapping[str, str]) -> dict[str, str]:
    """The size the form asks for: a preset's three values, none for the host's settings, else the three fields as
    given (Custom, or a post that names no size)."""
    choice = given.get(SIZE, "").strip() or CUSTOM
    if choice == CUSTOM or choice not in PRESETS:
        return {name: given.get(name, "").strip() for name in SIZED}
    preset = PRESETS[choice][1]
    return dict(zip(SIZED, preset, strict=True)) if preset is not None else {}


def arguments(given: Mapping[str, str], there: frozenset[str] = frozenset()) -> dict[str, object]:
    """The deploy operation's arguments of the form's fields: the name the one VM as the command line takes it, the
    host, the size (none for a VM there names, which is configured and never resized), the repositories, each where it
    is not empty; and then: signin where the box is ticked."""
    text = {name: given.get(name, "").strip() for name in FIELDS}
    vm = named(text["name"]) if text["name"] else Named(())
    made: dict[str, object] = {"names": list(vm.names)} if vm.names else {}
    made |= {"host": text["host"]} if text["host"] else {}
    kept = not (vm.one and len(vm.names) == 1 and patterns.named_vm(vm.names[0]) in there)
    made |= {name: value for name, value in sized(text).items() if value and kept}
    made |= {"repos": text["repos"]} if text["repos"] else {}
    return made | ({jobs.THEN: SIGNIN} if given.get(SIGNIN) == ON else {})


@functools.cache
def plan() -> tuple[str, ...]:
    """The stages a whole deploy's run declares at a controller, as the run's steps name them: the engine's chain
    (deploy.CHAIN), with no editor's stage, which a controller never runs (deploy.declared's controller), nor a quiet
    one; the golden template's said as run only where the fleet keeps golden images."""
    from claude_vm.engine import code, deploy

    said = []
    for stage in deploy.CHAIN.stages:
        if stage.key == code.STAGE or stage.quiet:
            continue
        label = stage.label[:1].upper() + stage.label[1:]
        said.append(f"{label}, where golden images are on" if stage.key == deploy.GOLDEN else label)
    return tuple(said)


def held_names(answer: Mapping[str, object], host: str) -> frozenset[str] | None:
    """The names of the VMs host's newest document holds, in the status operation's answer, each folded by the one
    rule (patterns.named_vm); None where no document of host's was read."""
    result = answer.get("result")
    hosts = result.get("hosts") if isinstance(result, Mapping) else None
    entry = hosts.get(host) if isinstance(hosts, Mapping) else None
    report = entry.get("report") if isinstance(entry, Mapping) else None
    vms = report.get("vms") if isinstance(report, Mapping) else None
    if not isinstance(vms, list):
        return None
    found = (vm.get("name") for vm in vms if isinstance(vm, Mapping))
    return frozenset(patterns.named_vm(name) for name in found if isinstance(name, str) and name)


def stage_named(name: str) -> str:
    """STAGED of name, with the deploy of name at a terminal said through the printer."""
    return printer.said(STAGED, {"name": name, "line": Line(DEPLOY, {"names": [name]}, "")})


def name_said(vm: Named, host: str, there: frozenset[str] | None) -> str:
    """What the form says of its name: a _ taken as -, and whether host's newest read holds that VM (Create configures
    it) or not (Create makes it); nothing of the host where its names were not read."""
    if not vm.one or len(vm.names) != 1:
        return ""
    name = vm.names[0]
    held = "" if there is None or not host else (THERE if patterns.named_vm(name) in there else FREE)
    return " ".join(said for said in (vm.said, held.format(name=name, host=host) if held else "") if said)


def room(found: capacity.Room, now: float) -> Place:
    """A host's room as its card says it at its read: the CPU threads and memory free of its nodes' totals, and how
    long ago that read was; UNROOMED where no node was read."""
    from claude_vm.status import model

    at = found.read_at
    age = READ.format(ago=told.ago(now - at)) if at is not None and told.number(at) else ""
    if not found.read:
        return Place(found.host, UNROOMED, age)
    free = max(0, round(found.threads - found.busy))
    memory = model.fmt_gib(max(found.memory - found.memory_used, 0.0))
    said = ROOM.format(free=free, threads=found.threads, memory=memory, total=model.fmt_gib(found.memory))
    return Place(found.host, said, age)


def roomed(block: object) -> capacity.Room | None:
    """The room a validate_only answer's capacity block (capacity.Room.said) carries, each node's figures finite; None
    where it carries none."""
    if not isinstance(block, Mapping) or not isinstance(block.get("host"), str):
        return None
    listed = block.get("nodes")
    nodes = []
    for node in listed if isinstance(listed, list) else []:
        if not isinstance(node, Mapping):
            continue
        figures = [_at(node.get(key)) for key in ("threads", "cpu", "memory", "memory_used")]
        if any(figure is None for figure in figures):
            continue
        threads, cpu, memory, used = (figure or 0.0 for figure in figures)
        nodes.append(capacity.Node(one_line(node.get("node"), 64), int(threads), cpu, memory, used))
    return capacity.Room(str(block["host"]), _at(block.get("read_at")), tuple(nodes))


def line(made: Mapping[str, object], alone: str = "") -> str:
    """The command the form makes, as the printer writes it, the host as its flag but the fleet's one host, alone; ""
    where it writes none."""
    host = "" if made.get("host") == alone else made.get("host")
    values = {name: value for name, value in made.items() if name not in ("host", jobs.THEN)}
    try:
        return printer.as_aw(Line(DEPLOY, values, host if isinstance(host, str) else ""))
    except ValueError:
        return ""


def sole(hosts: Sequence[str]) -> str:
    """The fleet's one host; "" where it has several, or none is known."""
    return hosts[0] if len(hosts) == 1 else ""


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
        if code == capacity.TOO_LARGE and isinstance(data, Mapping):
            return {SIZE: _too_large(data)}, []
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


def _too_large(data: Mapping[str, object]) -> str:
    from claude_vm.status import model

    memory = data.get("memory")
    held = {key: one_line(data.get(key), 64) for key in ("host", "node", "threads")}
    gib = model.fmt_gib(int(memory)) if isinstance(memory, str) and memory.isdigit() else one_line(memory, 64)
    return TOO_LARGE.format(**held, memory=gib)


def _held(one: Mapping[str, object]) -> str:
    said = {key: one_line(one.get(key), TEXT_MOST) for key in ("holder", "kind", "resource")}
    return HELD.format(**{**said, "kind": titles.worded(said["kind"])})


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


def holding(answer: Mapping[str, object]) -> str:
    """The job that holds the lock answer's request was refused for; "" for another answer."""
    data = screens._mapping(screens._mapping(answer.get("error")).get("data"))
    holder = data.get("holder") if data.get("code") == "lock.held" else None
    return holder if isinstance(holder, str) and patterns.full("job_id", holder) else ""


def renewals_of(found: Sequence[str], connection: sqlite3.Connection) -> dict[str, str]:
    """The title of each job of found that is a GitHub renewal, by what its stored arguments ask."""
    query = f"SELECT id, arguments FROM jobs WHERE kind = ? AND id IN ({', '.join('?' * len(found))})"
    rows = connection.execute(query, (names.RENEW_GITHUB, *found)).fetchall()
    return {str(job): titles.stored(names.RENEW_GITHUB, str(arguments)) for job, arguments in rows}


def _run(one: Mapping[str, object], now: float) -> Run:
    ident, state = one_line(one.get("id"), 64), one_line(one.get("state"), 32)
    kind = one_line(one.get("kind"), 64)
    started = one.get("started")
    words, pill = STATES.get(state, (state.capitalize() or "Not said", "warn"))
    host, named = one.get(listing.HOST), one.get("machines")
    verb = kind in VERBS
    listed = named if verb and isinstance(named, list) else []
    machines = tuple(name for name in listed if isinstance(name, str) and patterns.full("vm_name", name))
    began = isinstance(started, (int, float)) and told.number(started)
    return Run(
        id=ident,
        linked=patterns.full("job_id", ident),
        title=titles.titled(kind, machines),
        command=one_line(one.get("command"), TEXT_MOST) if verb else "",
        device=one_line(one.get("device"), 64),
        ago=told.ago(now - started) if began else "",
        state=state,
        words=words,
        pill=pill,
        open=state in OPEN_STATES,
        host=host if verb and isinstance(host, str) and patterns.full("current_host", host) else "",
        machines=machines,
        age=max(0, int(now - started)) if began else None,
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
    """The stages the last run.declared of events lists, each marked by the stage events after it, one never begun
    UNRUN once the run's end says it succeeded, with its seconds: its outcome's time less the time of its first event
    with no outcome, rounded half up, both finite and in order, at most LONGEST; None where no event declares the run.
    runs.js draws its stream by the same rule."""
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
        if event.get("kind") == END and not event.get("machine") and data.get("outcome") == jobs.SUCCEEDED:
            for staged in (stages or {}).values():
                if staged.mark == "todo":
                    staged.mark, staged.note = "skip", UNRUN
            continue
        text = event.get("text")
        staged = None if event.get("kind") != STAGE or stages is None or not isinstance(text, str) else stages.get(text)
        if staged is None:
            continue
        said = data.get("outcome")
        outcome = said if isinstance(said, str) else ""
        if not outcome:
            staged.mark, staged.note = "now", ""
            if not staged.started:
                staged.started, staged.start = True, _at(event.get("time"))
        else:
            staged.mark = "bad" if outcome == "failed" else "skip" if outcome == SKIPPED else "done"
            staged.note = SKIPPED if outcome == SKIPPED else ""
            staged.end = _at(event.get("time"))
    if stages is None:
        return None
    return tuple(Step(key, one.label, one.mark, _seconds(one), one.note) for key, one in stages.items())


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

    def drawn(
        given: Mapping[str, str], answer: Mapping[str, object], vm: Named, where: tuple[str, str], there: Held
    ) -> Form:
        """The form drawn again: where, its host and the fleet's one host, which its lines leave out."""
        host, alone = where
        values = {name: one_line(given.get(name, ""), TEXT_MOST) for name in FIELDS if name != "repos"}
        repos = given.get("repos", "")
        values["repos"] = one_line(repos, max(len(repos), 1))
        fields, said = refusals(answer)
        fields = fields if vm.one else {**fields, "name": vm.refused}
        signin = given.get(SIGNIN) == ON
        made = line(arguments(given, there or frozenset()), alone) if vm.one else ""
        one = vm.one and len(vm.names) == 1 and "name" not in fields
        held = one and there is not None and patterns.named_vm(vm.names[0]) in there
        login = _said("login", vm.names[0], "" if host == alone else host, only="claude") if one and signin else ""
        named_words = name_said(vm, host, there) if one else ""
        form = Form(values, (), fields, tuple(said), made, signin=signin, approval=waits(answer), named=named_words)
        return dataclasses.replace(form, held=held, login=login)

    def chosen(given: Mapping[str, str], found: Sequence[str]) -> str:
        """The host the form names, or the fleet's one host where it names none."""
        host = given.get("host", "").strip()
        return host or sole(found)

    async def read(caller: api.Caller) -> Mapping[str, object]:
        """The status operation's answer, as the caller: each host's newest document."""
        return await page.api.dispatch(api.Request(screens.STATUS, {}), caller)

    async def placed(caller: api.Caller, found: Sequence[str]) -> tuple[Place, ...]:
        """Each host of found with its room at its newest read, from one status read (capacity.rooms)."""
        result = (await read(caller)).get("result")
        rooms, now = capacity.rooms(result), clock()
        return tuple(room(rooms.get(host) or capacity.Room(host), now) for host in found)

    async def running_list(caller: api.Caller) -> str:
        """The newest list of the repositories still admitted or running that logs lists to caller, so the form
        follows it and starts no other; "" where none runs."""
        result = (await page.api.dispatch(api.Request(LOGS, {}), caller)).get("result")
        found = result.get("jobs") if isinstance(result, Mapping) else None
        listed = [one for one in found if isinstance(one, Mapping)] if isinstance(found, list) else []
        for one in listed:
            job = one.get("id")
            if one.get("kind") == names.LIST_GITHUB and one.get("state") in OPEN_STATES and isinstance(job, str):
                return job if patterns.full("job_id", job) else ""
        return ""

    async def projects(caller: api.Caller) -> tuple[str, ...]:
        """github_projects as the controller keeps it, read as the caller: none where it keeps none (its default, every
        repository), each name held to --repos's pattern."""
        from claude_vm.control.service import settings as kept

        result = (await page.api.dispatch(api.Request(kept.SHOWN, {}), caller)).get("result")
        held = result.get("settings") if isinstance(result, Mapping) else None
        found = held.get(PROJECTS) if isinstance(held, Mapping) else None
        listed = found if isinstance(found, list) else []
        return tuple(name for name in listed if isinstance(name, str) and patterns.full("repos", name) and name)

    async def form_drawn(request: Request, caller: api.Caller, form: Form, code: int = 200) -> Response:
        from claude_vm.control.job import github_repos

        found = form.hosts
        whole = dataclasses.replace(
            form,
            places=await placed(caller, found),
            plan=plan(),
            listing=names.LIST_GITHUB,
            following=await running_list(caller),
            unnamed=github_repos.UNNAMED,
            projects=await projects(caller),
        )
        return await shown(request, "new.html", code, active="new", title="New VM", form=whole)

    async def new(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        found, said = await hosts()
        values = dict.fromkeys(FIELDS, "") | {"host": found[0] if found else "", SIZE: SETTINGS}
        made = arguments(values | {SIGNIN: ON})
        form = Form(values, found, said=tuple(said), line=line(made, sole(found)), request=secrets.token_hex(16))
        return await form_drawn(request, caller, form)

    async def form_of(request: Request) -> tuple[api.Caller, dict[str, str]] | Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        given = taken(await request.body())
        if given is None or given.get(SIZE, CUSTOM) not in PRESETS:
            return refused(400)
        return caller, given

    async def named_on(caller: api.Caller, given: Mapping[str, str]) -> tuple[Named, tuple[str, str], Held]:
        """The form's name as taken, its host and the fleet's one host, and the names that host's newest read holds
        (None: not read, or no one name to look for)."""
        text = given.get("name", "").strip()
        vm = named(text) if text else Named(())
        found, _ = await hosts()
        host = chosen(given, found)
        if not vm.one or len(vm.names) != 1 or not host:
            return vm, (host, sole(found)), None
        return vm, (host, sole(found)), held_names(await read(caller), host)

    async def check(request: Request) -> Response:
        got = await form_of(request)
        if not isinstance(got, tuple):
            return got
        caller, given = got
        vm, where, there = await named_on(caller, given)
        params = {**arguments(given, there or frozenset()), jobs.VALIDATE_ONLY: True}
        answer = await page.api.dispatch(api.Request(DEPLOY, params), caller)
        form = drawn(given, answer, vm, where, there)
        result = answer.get("result")
        block = result.get(capacity.CAPACITY) if isinstance(result, Mapping) else None
        found = roomed(block)
        shown_room = None if found is None else dataclasses.asdict(room(found, clock()))
        said = {"line": form.line, "login": form.login, "refused": dict(form.refused), "said": list(form.said)}
        whole = {"name": form.named, "held": form.held, "room": shown_room, "capacity": block if found else None}
        return JSONResponse({**said, **whole})

    async def create(request: Request) -> Response:
        got = await form_of(request)
        if not isinstance(got, tuple):
            return got
        caller, given = got
        vm, where, there = await named_on(caller, given)
        request_id = given.get("request_id", "")
        params = {**arguments(given, there or frozenset()), jobs.REQUEST_ID: request_id}
        answer = await page.api.dispatch(api.Request(DEPLOY, params), caller) if vm.one or not vm.names else {}
        result = answer.get("result")
        job = result.get("id") if isinstance(result, Mapping) else None
        if isinstance(job, str) and patterns.full("job_id", job):
            return RedirectResponse(path(job), 303)
        error = answer if "error" in answer or not vm.one else {"error": {"message": WAITS.format(said="no job")}}
        form = drawn(given, error, vm, where, there)
        found, unread = await hosts()
        fresh = request_id if api._ID.fullmatch(request_id) and _code(answer) not in OWN else secrets.token_hex(16)
        again = dataclasses.replace(form, hosts=found, said=(*form.said, *unread), request=fresh)
        return await form_drawn(request, caller, again, 400)

    async def every(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        show, host = request.query_params.get("show", ALL), request.query_params.get("host", "")
        show = show if show in SHOWS else ALL
        host = host if patterns.full("current_host", host) else ""
        answer = await page.api.dispatch(api.Request(LOGS, {listing.HOST: host} if host else {}), caller)
        found, said = listed(answer, clock())
        plain = [run.id for run in found if run.title == titles.worded(names.RENEW_GITHUB)]
        renewals = await page.jobs.store.read(functools.partial(renewals_of, plain)) if plain else {}
        found = [dataclasses.replace(run, title=renewals.get(run.id, run.title)) for run in found]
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
        title = await page.jobs.store.read(functools.partial(_titled, job)) or "Run"
        run = dataclasses.replace(run, id=job, linked=True, title=title, command="", device="", host="", machines=())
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


def _titled(job: str, connection: sqlite3.Connection) -> str:
    """job's title, as its row in the runs' list says it; "" where the store holds no such job."""
    row = connection.execute("SELECT kind, arguments FROM jobs WHERE id = ?", (job,)).fetchone()
    return "" if row is None else titles.stored(str(row[0]), str(row[1]))


def _hosted(job: str, connection: sqlite3.Connection) -> dict[str, str] | None:
    placed = _placed(job, connection)
    if placed is None:
        return None
    return {name: placed.hosted if placed.many else "" for name in placed.names}
