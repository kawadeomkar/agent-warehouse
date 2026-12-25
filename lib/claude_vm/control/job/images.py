"""The kinds names.BUILD_IMAGES and names.COLLECT_IMAGES, rows of the scheduler: a host's golden image built by a job of
its own, its base template compared first and rebuilt by the job only through the token's storage grant (the seed
route), else its repair left to a computer as REPAIR; and the images their age gives up removed, every host's in one
job. Each host's pool's mark is judged first (engine/fleet.py's marked); names.READ_POOLS reads the marks alone (Pools).
Nothing here reaches the hypervisor as root (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import dataclasses
import functools
import hashlib
from collections.abc import Awaitable, Callable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, cast

from claude_vm.control import names
from claude_vm.control.service import api, jobs
from claude_vm.schema import patterns, printer
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.control.service.attention import Item
    from claude_vm.control.service.schedule import Scheduler
    from claude_vm.engine.routes import Route
    from claude_vm.pve.template import Compared

HOUR: Final = 3600
DAY: Final = 24 * HOUR
BUILD_ROW: Final = "images.build."
COLLECT_ROW: Final = "images.collect"
POOL_ROW: Final = "images.pool"
POOL_PERIOD: Final = 120
UNNAMED: Final = "pool.unnamed"
WAITS: Final = "The pool's mark on {host} names no control VM yet: the hand-over's last step names this one there."
UNREAD_POOL: Final = "The pool's mark could not be read: {why}"
HOST: Final = "host"
CONTROLLER: Final = "controller"
REPAIR: Final = "template.repair"
SAID: Final = "image"
TEMPLATE: Final = "template:{host}"
SUCCEEDED: Final = "succeeded"
FAILED: Final = "failed"
NO_ROOT: Final = (
    "{said} The controller holds no root on {host} and the token no grant to build it: run {line} at a computer,"
    " where the administrator's credential builds it."
)
UNROOTED: Final = "The base template on {host} waits for a computer: the controller holds no root there."
UNGRANTED: Final = "The base template on {host} waits for a computer: the seed route lacks its grant or storage."
OFF: Final = "Golden templates are off (proxmox_template_golden): none is built."
UNFILED: Final = "The build VM {identity}'s host key was not taken out of the key holder's known hosts ({code})."
UNBUILT: Final = "No golden template is built: {why}"
UNTENDED: Final = "The images could not be looked after: {why}"
ANOTHER: Final = "Nothing is done on {other}: this job builds on {host} alone, whose template it holds."
ARGUMENTS: Final[Mapping[str, Mapping[str, api.Own]]] = MappingProxyType(
    {
        names.BUILD_IMAGES: MappingProxyType(
            {HOST: api.Own("value", functools.partial(patterns.full, "current_host"), needed=True)}
        ),
        names.COLLECT_IMAGES: MappingProxyType({}),
        names.READ_POOLS: MappingProxyType({}),
    }
)


@dataclasses.dataclass(frozen=True)
class Row:
    """A row of the scheduler's: its name, the operation it starts, its period in seconds, and its arguments."""

    name: str
    operation: str
    period: int
    arguments: Mapping[str, str] = dataclasses.field(default_factory=dict)


class Failed(Exception):
    """A job of these kinds that could not do its work: why, one sentence."""


@dataclasses.dataclass(frozen=True)
class Opened:
    """A host as a job reaches it: its fleet.Host, the engine's run its workflows run under (its job registered on the
    job's ladder), the route to the build VM, and the public keys the build VM takes besides vm_ssh_public_keys (the
    fleet key's, which the job's ssh signs with through the key holder's relay)."""

    host: Any
    run: Any
    route: Any
    keys: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Unopened:
    """A host of a collection that was not opened: its name and why, one sentence; its line is its own (§16.11)."""

    name: str
    why: str


Hosts = Callable[["Context", str | None], Awaitable[Sequence[Opened | Unopened]]]


async def unwired(ctx: Context, host: str | None) -> Sequence[Opened | Unopened]:
    """No host opened: the refusing default of a kind built with no reach (production's is opening.Fleet's hosts)."""
    raise Failed("no host is opened from a job yet, so no image is built or collected")


def build_row(host: str) -> str:
    """The name of host's build row: BUILD_ROW and the first 12 hex digits of the host's SHA-256."""
    return BUILD_ROW + hashlib.sha256(host.encode()).hexdigest()[:12]


def rows(hosts: Sequence[str]) -> tuple[Row, ...]:
    """The rows of these kinds for the fleet's hosts: a build of each host each day, a collection of every host each
    hour."""
    built = (Row(build_row(host), names.BUILD_IMAGES, DAY, {HOST: host}) for host in hosts)
    return (*built, Row(COLLECT_ROW, names.COLLECT_IMAGES, HOUR))


async def put(scheduler: Scheduler, now: int, hosts: Sequence[str]) -> list[str]:
    """Each of rows(hosts) kept by the scheduler, due at now where it is missing or changed, else keeping its due time;
    a build row of a host hosts no longer names dropped. The names put. No hosts change no row: an empty fleet is never
    read as every host gone."""
    if not hosts:
        return []
    wanted = rows(hosts)
    await scheduler.drop(BUILD_ROW, {row.name for row in wanted})
    return [
        row.name
        for row in wanted
        if await scheduler.keep(row.name, row.operation, row.arguments, due_at=now, period=row.period)
    ]


def plan(kind: str, seeded: Callable[[str], bool]) -> jobs.Plan:
    """What a job of kind holds: a build its host's base template, exclusively where seeded says that host's settings
    take the seed route, on which the job may rebuild it, else shared, as a clone holds it; a collection nothing, which
    the images' ages and records keep apart from both (§16.11)."""
    build = kind == names.BUILD_IMAGES
    stages = ["template", "golden"] if build else ["read"] if kind == names.READ_POOLS else ["collect"]

    def locks(arguments: Mapping[str, object]) -> jobs.Locks:
        host = arguments.get(HOST)
        if not build or not isinstance(host, str):
            return {}
        return {TEMPLATE.format(host=host): jobs.Mode.EXCLUSIVE if seeded(host) else jobs.Mode.SHARED}

    return jobs.Plan(locks, lambda arguments: stages)


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a job of these kinds is opened with (starter.Grants): its kind, for a build's own host, whose change
    token alone it is given, and for a collection's controller, which is given every host's."""
    host = arguments.get(HOST)
    if method == names.BUILD_IMAGES:
        return (method, host) if isinstance(host, str) and patterns.full("current_host", host) else None
    return (method, CONTROLLER) if method in (names.COLLECT_IMAGES, names.READ_POOLS) else None


async def said(run: Any, items: Sequence[Item], host: Any) -> None:
    """The repair waiting finds, which a job never offers (Q8, card L59b), said on run as the template's line with its
    command (engine/report.py's say), or why where it refuses the template; nothing where none waits."""
    from claude_vm.engine import report

    found = await waiting(items, host)
    if found is None:
        return
    text, command = (found, "") if isinstance(found, str) else _repair_line(found)
    report.say(run, None, "template", text, command)


def _repair_line(item: Item) -> tuple[str, str]:
    from claude_vm.engine import report

    text, command = (item.line.get(each) for each in ("text", "command"))
    left = command if isinstance(command, str) and not report.PLACEHOLDER.search(command) else ""
    return str(text or ""), left if left.splitlines() == [left] else ""


async def waiting(items: Sequence[Item], host: Any) -> Item | str | None:
    """The repair of the base template of host, the fleet.Host a deploy opened, where the list holds it: the item while
    engine/template.py's judged finds the template one a build is for, or cannot read it; why, where it refuses the
    template, as the item's command would; None elsewhere."""
    import asyncio

    from claude_vm.engine import template

    found = [item for item in items if (item.kind, item.machine) == (REPAIR, host.name)]
    if not found:
        return None
    try:
        now = await asyncio.to_thread(template.judged, host, _settings(host))
    except template.Refused as refused:
        return _sentence(refused)
    except _read_faults():
        return found[0]
    return None if now.usable else found[0]


@dataclasses.dataclass(frozen=True)
class Build:
    """The kind names.BUILD_IMAGES, of the host its one argument names: built (the function) on each host hosts
    opens, each apart."""

    hosts: Hosts = unwired

    async def __call__(self, ctx: Context) -> str:
        host = ctx.arguments.get(HOST)
        if set(ctx.arguments) != {HOST} or not isinstance(host, str) or not patterns.full("current_host", host):
            raise Failed(f"{ctx.method} takes the host it builds on, and nothing else")
        opened = await self.hosts(ctx, host)
        others = sorted({each.host.name for each in opened if isinstance(each, Opened)} - {host})
        for other in others:
            ctx.emit(SAID, other, ANOTHER.format(other=other, host=host))
        if others:
            raise Failed(f"the hosts opened for {ctx.method} of {host} name {', '.join(others)} besides")
        return await _each(ctx, opened, built, UNBUILT)


@dataclasses.dataclass(frozen=True)
class Collect:
    """The kind names.COLLECT_IMAGES: collected (the function) on every host hosts opens, each apart."""

    hosts: Hosts = unwired

    async def __call__(self, ctx: Context) -> str:
        if ctx.arguments:
            raise Failed(f"{ctx.method} takes no arguments")
        return await _each(ctx, await self.hosts(ctx, None), collected, UNTENDED)


@dataclasses.dataclass(frozen=True)
class Pools:
    """The kind names.READ_POOLS (card L43's fourth round): the mark of the pool of every host hosts opens, read, one
    naming no control VM yet said and told by an UNNAMED event, the job succeeding; failed where a host was not opened
    or its mark refuses this controller otherwise (engine/fleet.py's unnamed)."""

    hosts: Hosts = unwired

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        from claude_vm.engine import fleet

        if ctx.arguments:
            raise Failed(f"{ctx.method} takes no arguments")
        opened = await self.hosts(ctx, None)
        if not opened:
            raise Failed("no host is opened")
        ended: list[bool] = []
        for each in opened:
            if isinstance(each, Unopened):
                ctx.emit(SAID, each.name, UNREAD_POOL.format(why=each.why.rstrip(".") + "."))
                ended.append(False)
                continue
            ctx.register(each.run.job)
            try:
                waits = await asyncio.to_thread(fleet.unnamed, each.host)
            except Exception as error:
                ctx.emit(SAID, each.host.name, UNREAD_POOL.format(why=_sentence(error).rstrip(".") + "."))
                ended.append(False)
                continue
            if waits:
                ctx.emit(UNNAMED, each.host.name, WAITS.format(host=each.host.name))
            ended.append(True)
        return SUCCEEDED if all(ended) else FAILED


async def _each(
    ctx: Context, opened: Sequence[Opened | Unopened], work: Callable[[Context, Opened], Awaitable[bool]], unworked: str
) -> str:
    import asyncio

    from claude_vm.engine import fleet

    if not opened:
        raise Failed("no host is opened")
    ended: list[bool] = []
    for each in opened:
        if isinstance(each, Unopened):
            ctx.emit(SAID, each.name, unworked.format(why=each.why.rstrip(".") + "."))
            ended.append(False)
            continue
        ctx.register(each.run.job)
        try:
            await asyncio.to_thread(fleet.marked, each.host)
            ended.append(await work(ctx, each))
        except Exception as error:
            ctx.emit(SAID, each.host.name, unworked.format(why=_sentence(error).rstrip(".") + "."))
            ended.append(False)
    return SUCCEEDED if all(ended) else FAILED


async def built(ctx: Context, each: Opened) -> bool:
    """each's base template made usable where the job may (based), then, where golden images are on, the golden of its
    key built by engine/golden.py, the build VM taking each's keys: whether it was, or needs no build. Raises what
    stopped it."""
    import asyncio

    from claude_vm.engine import golden
    from claude_vm.fleet import overrides

    host = each.host
    found = await based(ctx, each)
    if found is None:
        return True
    if not golden.on(host):
        ctx.emit(SAID, host.name, OFF)
        return True
    disk = overrides.capital("disk", str(host.values["vm_disk_size"].value))
    key = await asyncio.to_thread(golden.digest, host)
    choice = await asyncio.to_thread(golden.select, host, "", disk, found, key_digest=key)
    want = golden.wanted([choice])
    if want is None:
        ctx.emit(SAID, host.name, choice.said or f"The golden template {choice.golden_name} is fresh.")
        return True
    from claude_vm.engine.routes import Filing

    route = each.route
    filing = route if isinstance(route, Filing) or route is None else Filing(route, ctx.file, ctx.unfile)
    try:
        wanted = dataclasses.replace(want, vms=())
        made = await golden.build(each.run, host, cast("Route | None", filing), wanted, keys=each.keys)
    finally:
        await _unfiled(ctx, host.name, () if filing is None else filing.filed)
    for text in made.said:
        ctx.emit(SAID, host.name, text)
    return not made.failed


async def _unfiled(ctx: Context, host: str, filed: Sequence[str]) -> None:
    """Each build VM filed (routes.Filing) taken out of the hosts the fleet key signs for, once its build has ended:
    deleted, or made the template, which no login reaches; one that is not, said."""
    for identity in dict.fromkeys(filed):
        try:
            await ctx.unfile(identity)
        except api.Refused as refused:
            ctx.emit(SAID, host, UNFILED.format(identity=identity, code=refused.code))


async def based(ctx: Context, each: Opened) -> Compared | None:
    """each's base template as a VM may be cloned from, judged first by engine/template.py's judged, compare's GETs, on
    either route; where it is to be built, on the seed route ensure with nobody there, which rebuilds through the
    token's grant alone. REPAIR said and None where init's line answers what the seed route lacks, and on the root SSH
    route; Failed for a template judged refused, a read or a rebuild that failed."""
    import asyncio

    from claude_vm.engine import template
    from claude_vm.engine.access import API_ROUTE

    host = each.host
    settings = _settings(host)
    try:
        found = await asyncio.to_thread(template.judged, host, settings)
    except template.Refused as refused:
        ctx.emit(SAID, host.name, _sentence(refused))
        raise Failed(f"the base template on {host.name} is refused") from None
    except _read_faults() as error:
        raise Failed(f"the base template on {host.name} could not be read: {_sentence(error)}") from None
    if found.usable:
        return found
    if settings.get("proxmox_template_route") == API_ROUTE:
        try:
            return await template.ensure(each.run, host, settings, terminal=False)
        except template.Ungranted as error:
            _repair(ctx, host.name, UNGRANTED, _sentence(error), error.line)
            return None
        except template.Refused as error:
            ctx.emit(SAID, host.name, _sentence(error))
            raise Failed(f"the base template on {host.name} was not built") from None
    said = printer.said(NO_ROOT, {"said": found.said(), "host": host.name, "line": found.line})
    again = printer.line("deploy", {"only": "template"}, refused=False, host_flag=host.host_flag)
    _repair(ctx, host.name, UNROOTED, said, again)
    return None


async def collected(ctx: Context, each: Opened) -> bool:
    """The build VMs other runs left and the goldens past their age on each's host deleted, by engine/golden.py's
    leftovers and collect, each line said: True. Raises what stopped it."""
    import asyncio

    from claude_vm.engine import golden

    host = each.host
    left = await asyncio.to_thread(golden.leftovers, host, "")
    past = await asyncio.to_thread(golden.collect, host)
    for text in (*left.said, *past.said):
        ctx.emit(SAID, host.name, text)
    return True


def _repair(ctx: Context, host: str, short: str, said: str, command: str) -> None:
    ctx.emit(SAID, host, said)
    ctx.emit(REPAIR, host, short.format(host=host), command=command)


def _settings(host: Any) -> dict[str, object]:
    return {name: value.value for name, value in host.values.items()}


def _read_faults() -> tuple[type[Exception], ...]:
    from claude_vm.engine import fleet
    from claude_vm.pve.answers import ProxmoxError
    from claude_vm.vendors.transport import TransportError

    return (ProxmoxError, TransportError, fleet.Refused)


def _sentence(error: BaseException) -> str:
    from claude_vm.engine import fleet

    return one_line(fleet.sentence(error) if isinstance(error, Exception) else str(error), 600)
