"""`deploy --check` (card G20; §16.4): the refusals a real run would make, then what it
would change on each VM, the system layer by layer 1's deep diff and layer 2 by each step's own difference. Nothing
of Proxmox's, of a VM's or of the fleet's is changed."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, override

from ..guest import layer1
from ..schema.printer import said
from ..schema.words import EXITS, Line
from ..ssh import hostkeys, runner
from . import claims, configure, create, fleet, report, routes, template

if TYPE_CHECKING:
    from ..guest.layer2 import step as steps
    from ..runs.attached import Context

VERDICTS = ("would change", "would apply", "not evaluated", "would not change")
LABELS = {step.key: step.label for step in configure.STEPS}
SYSTEM = "the system layer"
REST = "what runs after it"

BUILDS = "{found} A deploy builds it first."
CREATES = (
    "{name}: no VM of the fleet's has this name, so {line} would create it, with {cores} cores, {memory} MiB of memory"
    " and a {disk} disk."
)
WAITS = (
    "{name}: a clone sent for it by job {job}, which no longer runs, may still be under way, so {line} would wait for"
    " it and go on with the VM it makes."
)
REFUSES = "a deploy would refuse it, creating nothing"
UNFINISHED = "{name}: its provision is not finished, so nothing on it was read: {line} finishes it, then configures it."
LEFT_UNFINISHED = "not provisioned yet"
STOPS = "{why} Check mode went no further there, so the tasks after it are not said."


@dataclasses.dataclass(frozen=True)
class Found:
    """One task of the system layer, or one step after it, as a check finds it: its verdict (one of VERDICTS), what it
    is about, and its difference or why it was not evaluated ("" for neither)."""

    verdict: str
    what: str
    detail: str = ""


def counted(found: Iterable[Found]) -> str:
    """How many of found have each verdict, those none has left out: "2 would change, 5 would not change"."""
    verdicts = [each.verdict for each in found]
    return ", ".join(f"{verdicts.count(each)} {each}" for each in VERDICTS if each in verdicts)


def told(name: str, title: str, found: Sequence[Found]) -> str:
    """The report of found on the VM name: how many of each verdict, then each that is not as its settings have it,
    its detail indented under it."""
    lines = [f"{name}: {title}: {counted(found)}."]
    for verdict in VERDICTS[:-1]:
        for each in found:
            if each.verdict == verdict:
                lines.append(f"{verdict}: {each.what}")
                lines += [f"  {line}" for line in each.detail.splitlines()]
    return "\n".join(lines)


@dataclasses.dataclass(eq=False)
class Checking(configure.Configuring):
    """One VM's configure, only read: every refusal of a real one (Configuring's own), then what it would change. chain:
    the real run is a bare deploy, which provisions the VM first."""

    chain: bool = False

    @override
    async def _configure(self) -> None:
        if self.chain and not self._provisioned():
            text = said(UNFINISHED, {"name": self.name, "line": self.line()})
            report.say(self.ctx, self.key, "vm", text, "")
            self.ended_as = LEFT_UNFINISHED
            return
        await super()._configure()

    def _provisioned(self) -> bool:
        """Whether a deploy's provision leaves the VM as it is: its record provisioned, and the key of one that runs
        filed here, or filed once before."""
        found = self.target.record
        if found is None or not found.provisioned or found.stage == "cloning":
            return False
        if found.keyed or not self.target.running:
            return True
        return bool(hostkeys.kept(runner.KNOWN_HOSTS, self.target.identity))

    @override
    async def _claim(self) -> None:
        """Another computer's line on the VM met as the real run meets it, with no line written."""
        assert self.mine is not None
        rule, over = str(self.values["machine_claims"]), self.takes_over()
        try:
            met = claims.stand_back(self.name, self.target.record, self.mine, rule, False, over)
        except claims.Claimed as claimed:
            settings = claims.given(self.plan.asked)
            sentence = claims.said(self.name, claimed.met, rule, False, over, settings=settings)
            raise configure.Failed(sentence) from None
        if met:
            report.say(self.ctx, self.key, "vm", met, "")

    @override
    async def _change(self, found: object) -> None:
        reached = await self._reach()
        read = [*await self._system_found(reached), *await self._steps_found(reached)]
        self.ended_as = f"checked: {counted(read)}" if read else "checked"

    def _going(self) -> None:
        if self.ctx.cancelled.is_set():
            raise configure.Failed(f"{self.name}: stopped")

    async def _system_found(self, reached: runner.Target) -> list[Found]:
        """The system play's tasks for the parts asked, Tailscale's package among them, as check mode finds them, said;
        Failed where layer 1 could read none."""
        parts = self.plan.system_parts
        if configure.TAILSCALE in self.plan.parts and self.values.get("vpn") == configure.TAILSCALE:
            parts = (*parts, configure.TAILSCALE)
        if not parts:
            return []
        self.step("system")
        checked = await self._play(layer1.check, reached, parts, "system")
        if await self._past_the_package_step(reached, parts, configure.PACKAGES_WOULD_PASS):
            checked = await self._play(layer1.check, reached, parts, "system-again", wait=False)
        self._going()
        why = self._failed(checked.ended)
        found = [
            Found(each.verdict, f"{each.part} : {each.task}" if each.part else each.task, each.diff)
            for each in checked.tasks
        ]
        if why and (checked.ended.counts.unreachable or not found):
            self.step("system", "failed", why)
            raise configure.Failed(why, own=True)
        report.say(self.ctx, self.key, "configure", told(self.name, SYSTEM, found), "")
        if why:
            report.say(self.ctx, self.key, "configure", STOPS.format(why=why if why.endswith(".") else f"{why}."), "")
        self.step("system", "done")
        return found

    async def _steps_found(self, reached: runner.Target) -> list[Found]:
        """Each step of layer 2's parts asked, from its own read of the VM, said."""
        from ..guest.layer2 import step as layer

        context = self.context(reached)
        found: list[Found] = []
        for part in configure.LAYER_2:
            for each in configure.layer_2(part) if part in self.plan.parts else ():
                self.step(each.name)
                for checked in await layer.check_steps(context, (each,)):
                    change = checked.difference
                    what = change.what if change is not None else LABELS.get(checked.name, checked.name)
                    detail = checked.why if change is None else f"{change.now} -> {change.wanted}"
                    found.append(Found(checked.verdict, what, detail))
                self._going()
                self.step(each.name, "done")
        if found:
            report.say(self.ctx, self.key, "configure", told(self.name, REST, found), "")
        if "claude_code" in self.plan.parts:
            await self._signed_out(context)
        return found

    async def _signed_out(self, context: steps.Context) -> None:
        """A VM Claude Code is not signed in on said, with the line that signs it in. One whose login could not be read
        is Remote Control's step, said as not evaluated."""
        from ..guest.layer2.step import Failed
        from . import login, signin_claude

        target = login.Target(self.name, self.key, context, self.ctx, self.host.host_flag, self.target)
        try:
            state = await signin_claude.Claude().state(target)
        except Failed:
            return
        if state.wanted:
            report.say(self.ctx, self.key, signin_claude.NAME, state.said, state.left)


async def _made(
    ctx: Context, host: fleet.Host, requested: fleet.Requested, plan: configure.Plan, terminal: bool
) -> None:
    """The chain's links before a configure, read alone: the base template, and each VM a deploy would create, said,
    or its size's refusal (create.too_large) where its node was read. fleet.Refused, for the whole run, where the
    template or a new VM would be refused."""
    import asyncio

    settings = {name: value.value for name, value in host.values.items()}
    try:
        found, builds = await template.foreseen(ctx, host, settings, terminal=terminal)
    except template.Refused as refused:
        raise fleet.Refused(str(refused)) from None
    text = found.said() if builds is None else BUILDS.format(found=found.said())
    report.say(ctx, None, template.STAGE, text, "")
    room = None
    if requested.new:
        create.reachable(host)
        if builds is None:
            await asyncio.to_thread(create.source_of, host)
        room, unread = await asyncio.to_thread(create.node_room, host, found.node)
        if unread:
            report.say(ctx, None, "vm", unread, "")
    capacity = Line("status", {"only": "capacity"}, host_flag=host.host_flag)
    waiting = {lost.name: lost.job for lost in requested.lost}
    for name in requested.new:
        refused = ""
        if room is not None and name not in waiting:
            refused = create.too_large(name, create.Size(), settings, room, capacity, REFUSES)
        if refused:
            report.say(ctx, None, "vm", refused, "")
            continue
        fields = {
            "name": name,
            "line": claims.rerun("deploy", plan.asked, host.host_flag, names=[name]),
            "cores": settings["vm_cores"],
            "memory": settings["vm_memory_mb"],
            "disk": settings["vm_disk_size"],
            "job": waiting.get(name, ""),
        }
        report.say(ctx, None, "vm", said(WAITS if name in waiting else CREATES, fields), "")


async def check(
    ctx: Context, host: fleet.Host, names: Sequence[str], plan: configure.Plan, *, chain: bool, terminal: bool
) -> int:
    """`deploy --check` on host for names, or for every VM a configure would change where none is named: plan's parts,
    and with chain, what a bare deploy does before them. The exit status: 0 with a report, a VM refused or not. Refused
    (the fleet's, the route's) where the real run would be, whole."""
    import asyncio

    from ..runs import fleet_run

    requested = await asyncio.to_thread(fleet.requested, host, tuple(names), create=chain, change=True)
    for line in requested.said:
        report.say(ctx, None, "fleet", line, "")
    route = await routes.settle(ctx, host)
    if chain:
        await _made(ctx, host, requested, plan, terminal)
    if requested.targets:
        failures = configure.Failures()
        ctx.job.listen(failures)
        mine = await asyncio.to_thread(claims.this, ctx.job)
        checkings = {
            target.identity: Checking(ctx, host, route, plan, target, failures, mine=mine, chain=chain)
            for target in requested.targets
        }
        await route.ready()
        await fleet_run.each(ctx, list(checkings), lambda key: checkings[key].run(), fleet.forks(host))
    return EXITS["cancelled"] if ctx.cancelled.is_set() else EXITS["done"]
