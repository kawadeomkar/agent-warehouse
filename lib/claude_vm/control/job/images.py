"""The kinds names.BUILD_IMAGES and names.COLLECT_IMAGES, two rows of the scheduler: each host's golden image built by a
job of its own, its base template compared first and rebuilt by the job only through the token's storage grant (the
seed route), else its repair left to a computer as REPAIR; and the images their age gives up removed. Nothing here
reaches the hypervisor as root (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import dataclasses
import sqlite3
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names
from claude_vm.control.service import jobs
from claude_vm.schema import printer
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.control.service.attention import Item
    from claude_vm.control.service.schedule import Scheduler
    from claude_vm.pve.template import Compared

HOUR: Final = 3600
DAY: Final = 24 * HOUR
BUILD_ROW: Final = "images.build"
COLLECT_ROW: Final = "images.collect"
CONTROLLER: Final = "controller"
REPAIR: Final = "template.repair"
SAID: Final = "image"
TEMPLATE: Final = "template:{host}"
NEW: Final = "new VMs"
SUCCEEDED: Final = "succeeded"
FAILED: Final = "failed"
NO_ROOT: Final = (
    "{said} The controller holds no root on {host} and the token no grant to build it: run {line} at a computer,"
    " where the administrator's credential builds it."
)
OFF: Final = "Golden templates are off (proxmox_template_golden): none is built."
UNTENDED: Final = "The images could not be looked after: {why}"


@dataclasses.dataclass(frozen=True)
class Row:
    """A row of the scheduler's: its name, the operation it starts, and its period in seconds."""

    name: str
    operation: str
    period: int


ROWS: Final = (Row(BUILD_ROW, names.BUILD_IMAGES, DAY), Row(COLLECT_ROW, names.COLLECT_IMAGES, HOUR))


class Failed(Exception):
    """A job of these kinds that could not do its work: why, one sentence."""


@dataclasses.dataclass(frozen=True)
class Opened:
    """A host as a job reaches it: its fleet.Host, the engine's run its workflows run under (its job registered on the
    job's ladder), and the route to the build VM."""

    host: Any
    run: Any
    route: Any


Hosts = Callable[["Context"], Awaitable[Sequence[Opened]]]


async def unwired(ctx: Context) -> Sequence[Opened]:
    """No host opened: what the kinds are given until the controller's fleet is opened from a job."""
    raise Failed("no host is opened from a job yet, so no image is built or collected")


async def put(scheduler: Scheduler, now: int) -> list[str]:
    """Each row of ROWS put, due at now, where the schedules have none of its name or one of another operation,
    arguments or period; a row as it is keeps its due time. The names put."""
    kept = await scheduler.store.read(_kept)
    wanted = [row for row in ROWS if kept.get(row.name) != (row.operation, "{}", row.period)]
    for row in wanted:
        await scheduler.put(row.name, row.operation, due_at=now, period=row.period)
    return [row.name for row in wanted]


def plan(kind: str, hosts: Callable[[], Sequence[str]]) -> jobs.Plan:
    """What a job of kind holds: a build each host's base template exclusively, for each host hosts names, which it may
    rebuild and clones; a collection nothing, which the images' ages and records keep apart from both (§16.11)."""
    build = kind == names.BUILD_IMAGES
    stages = ["template", "golden"] if build else ["collect"]

    def locks(arguments: Mapping[str, object]) -> jobs.Locks:
        return {TEMPLATE.format(host=host): jobs.Mode.EXCLUSIVE for host in hosts()} if build else {}

    return jobs.Plan(locks, lambda arguments: stages)


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a job of these kinds is opened with (starter.Grants): its kind, for the controller."""
    return (method, CONTROLLER) if method in (names.BUILD_IMAGES, names.COLLECT_IMAGES) else None


def offered(items: Sequence[Item], host: str, kind: str) -> Item | None:
    """The repair deploy offers first at a device of kind, where the list holds host's base template's: at a computer
    alone, which holds the administrator's credential; None elsewhere."""
    from claude_vm.control.service.admission import Kind

    found = [item for item in items if (item.kind, item.machine) == (REPAIR, host)]
    return found[0] if found and kind == Kind.COMPUTER else None


@dataclasses.dataclass(frozen=True)
class Build:
    """The kind names.BUILD_IMAGES: for each host hosts opens, built (the function), every host's apart."""

    hosts: Hosts = unwired

    async def __call__(self, ctx: Context) -> str:
        _plain(ctx)
        ended = [await built(ctx, each) for each in await self.hosts(ctx)]
        return SUCCEEDED if all(ended) else FAILED


@dataclasses.dataclass(frozen=True)
class Collect:
    """The kind names.COLLECT_IMAGES: for each host hosts opens, collected (the function), every host's apart."""

    hosts: Hosts = unwired

    async def __call__(self, ctx: Context) -> str:
        _plain(ctx)
        ended = [await collected(ctx, each) for each in await self.hosts(ctx)]
        return SUCCEEDED if all(ended) else FAILED


async def built(ctx: Context, each: Opened) -> bool:
    """each's base template made usable where the job may (based), then, where golden images are on, the golden of its
    key built by engine/golden.py, a build that ends unmade said and never a failure: whether nothing failed."""
    import asyncio

    from claude_vm.engine import golden
    from claude_vm.fleet import overrides
    from claude_vm.guest import image

    ctx.register(each.run.job)
    host = each.host
    try:
        found = await based(ctx, each)
    except Failed as error:
        ctx.emit(SAID, host.name, f"No golden template is built: {error}.")
        return False
    if found is None:
        return True
    if not golden.on(host):
        ctx.emit(SAID, host.name, OFF)
        return True
    disk = overrides.capital("disk", str(host.values["vm_disk_size"].value))
    try:
        key = await asyncio.to_thread(golden.digest, host)
        choice = await asyncio.to_thread(golden.select, host, "", disk, found, key_digest=key)
    except (image.Refused, *_read_faults()) as error:
        ctx.emit(SAID, host.name, f"No golden template is built: {_sentence(error)}")
        return False
    want = golden.wanted([choice])
    if want is None:
        ctx.emit(SAID, host.name, choice.said or f"The golden template {choice.golden_name} is fresh.")
        return True
    made = await golden.build(each.run, host, each.route, dataclasses.replace(want, vms=(NEW,)))
    for text in made.said:
        ctx.emit(SAID, host.name, text)
    return True


async def based(ctx: Context, each: Opened) -> Compared | None:
    """each's base template as a VM may be cloned from: on the seed route, engine/template.py's ensure with nobody
    there, which rebuilds through the token's grant alone; otherwise compare's GETs alone. Where it is to be built and
    this job may not, REPAIR, with its command, and None; a refused template, or a read or rebuild that failed, said."""
    import asyncio

    from claude_vm.engine import template
    from claude_vm.engine.access import API_ROUTE
    from claude_vm.pve.template import BUILT_FOR, DIFFERENT

    host = each.host
    settings = {name: value.value for name, value in host.values.items()}
    repair = printer.line("deploy", {"only": "template"}, refused=False, host_flag=host.host_flag)
    if settings.get("proxmox_template_route") == API_ROUTE:
        try:
            return await template.ensure(each.run, host, settings, terminal=False)
        except template.Failed as error:
            ctx.emit(SAID, host.name, _sentence(error))
            raise Failed(f"the base template on {host.name} was not rebuilt") from None
        except template.Refused as error:
            ctx.emit(REPAIR, host.name, _sentence(error), command=getattr(error, "line", repair))
            return None
    try:
        found = await asyncio.to_thread(
            template.compare, host.client, settings, pool=host.pool, host_flag=host.host_flag
        )
    except _read_faults() as error:
        raise Failed(f"the base template on {host.name} could not be read: {_sentence(error)}") from None
    if found.usable:
        return found
    if found.custom or found.outcome not in BUILT_FOR or (found.outcome == DIFFERENT and not found.rebuild):
        ctx.emit(SAID, host.name, found.said())
        raise Failed(f"the base template on {host.name} is refused")
    said = printer.said(NO_ROOT, {"said": found.said(), "host": host.name, "line": found.line})
    ctx.emit(REPAIR, host.name, said, command=repair)
    return None


async def collected(ctx: Context, each: Opened) -> bool:
    """The build VMs other runs left and the goldens past their age on each's host deleted, by engine/golden.py's
    leftovers and collect, each line said: whether the pool could be looked after."""
    import asyncio

    from claude_vm.engine import golden

    ctx.register(each.run.job)
    host = each.host
    try:
        left = await asyncio.to_thread(golden.leftovers, host, "")
        past = await asyncio.to_thread(golden.collect, host)
    except (golden.Failed, *_read_faults()) as error:
        ctx.emit(SAID, host.name, UNTENDED.format(why=_sentence(error)))
        return False
    for text in (*left.said, *past.said):
        ctx.emit(SAID, host.name, text)
    return True


def _read_faults() -> tuple[type[Exception], ...]:
    from claude_vm.engine import fleet
    from claude_vm.pve.answers import ProxmoxError
    from claude_vm.vendors.transport import TransportError

    return (ProxmoxError, TransportError, fleet.Refused)


def _sentence(error: BaseException) -> str:
    from claude_vm.engine import fleet

    return one_line(fleet.sentence(error) if isinstance(error, Exception) else str(error), 600)


def _plain(ctx: Context) -> None:
    if ctx.arguments:
        raise Failed(f"{ctx.method} takes no arguments")


def _kept(connection: sqlite3.Connection) -> dict[str, tuple[str, str, int | None]]:
    rows = connection.execute("SELECT name, operation, arguments, period FROM schedules").fetchall()
    return {name: (operation, arguments, period) for name, operation, arguments, period in rows}
