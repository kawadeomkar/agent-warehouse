"""The base's verbs as kinds of job (card L21a): names.DEPLOY runs engine/deploy.py's own reading and walk on the host
its job opens for the run, under the job's account, granted that host's change token, the vault's values a deploy
reads and the fleet key's signatures; its drawing, its words and its end carried as events (control/job/drawn.py), so
that its client says and exits what the run would at a computer; a stop waits for the run's shield, up to the job's
grace (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import os
import threading
from collections.abc import Awaitable, Callable, Generator, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, override

from claude_vm.control import names
from claude_vm.control.job import drawn, images
from claude_vm.control.service import api, jobs
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import EXITS
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context

HOST: Final = "host"
HOSTED: Final = "hosted"
MANY: Final = "many"
VM: Final = "vm:{host}/{name}"
VMS: Final = "vms:{host}"
UNOPENED: Final = "deploy.unopened"
UNHOSTED: Final = "deploy.unhosted"
UNKNOWN: Final = "deploy.host_unknown"
REFUSALS: Final[Mapping[str, api.Error]] = {
    UNOPENED: api.Error(api.LIVE, "the controller holds no fleet yet, so it deploys to no host"),
    UNHOSTED: api.Error(api.LIVE, "the controller's fleet holds several hosts: name the one with --host"),
    UNKNOWN: api.Error(api.LIVE, "the controller's fleet holds no host of that name"),
}
HELD: Final = (
    "error: deploy --repos: {name} is a machine the fleet holds by now, so its list of repositories is a change, which"
    " waits for a person's approval while the GitHub App's opt-in is on: nothing was changed on it. Ask again, and the"
    " request waits for that approval."
)
ROUTED: Final[Mapping[str, str]] = MappingProxyType(
    {
        "github_projects_api_url": "github_token, to the server that lists the repositories",
        "tailscale_login_server": "tailscale_auth_key, to the control server a VM joins",
        "tailscale_up_args": "tailscale_auth_key, to the control server a join's flags may name",
        "tls_ca_file": "the host's token, vm_password, github_token and tailscale_auth_key, to a server it vouches for",
    }
)
ROUTING: Final = (
    "error: --set {name} is refused at a controller: it chooses where the vault sends {sent}, which a run's --set"
    " never chooses there. Change the setting itself, for every run: nothing was run."
)
UNALLOWED: Final = (
    "error: --set {name} is not an agent's to give: an agent changes only the settings the agents' server lets it,"
    " once a person confirms: nothing was run."
)
DONE: Final = "done"
UNHANDLED: Final = "an error the run did not handle: {error}"
STEP: Final = 0.05

Open = Callable[["Context", str, Sequence[str]], Awaitable[images.Opened]]
Opted = Callable[["Context"], Awaitable[bool]]


class Failed(Exception):
    """A job of these kinds that could not run its verb: why, one sentence."""


async def unopened(ctx: Context, host: str, words: Sequence[str]) -> images.Opened:
    """No host opened: what the kinds are given until the controller's fleet is opened from a job."""
    raise Failed(f"no host is opened for a run from a job yet, so {ctx.method} runs on none")


async def unknown(ctx: Context) -> bool:
    """The opt-in unread: taken for on, so a list's change is never let through unapproved."""
    return True


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a deploy is opened with (starter.Grants): its kind, for the host the service named (HOSTED)."""
    host = arguments.get(HOSTED)
    if method != names.DEPLOY or not isinstance(host, str) or not patterns.full("current_host", host):
        return None
    return method, host


def plan() -> jobs.Plan:
    """What a deploy holds, as a run at a computer does (runs/lock_sets.py): its host's VMs (VMS) exclusively where it
    names none and for --only template, else shared beside each VM it names, exclusively; its host's base template,
    shared as a clone holds it, exclusively for --only template, which may build it; --check, a dry run, nothing. Its
    stages, its links' (engine/deploy.py's LINKS)."""
    from claude_vm.engine import deploy, template

    def locks(arguments: Mapping[str, object]) -> jobs.Locks:
        host = arguments.get(HOSTED)
        if not isinstance(host, str) or arguments.get("check") is True:
            return {}
        stage = deploy.stage_of(arguments)
        named = arguments.get("names")
        vms = [_taken(str(name)) for name in named] if isinstance(named, list) and stage != template.STAGE else []
        exclusive, shared = jobs.Mode.EXCLUSIVE, jobs.Mode.SHARED
        held = {
            VMS.format(host=host): shared if vms else exclusive,
            images.TEMPLATE.format(host=host): exclusive if stage == template.STAGE else shared,
        }
        held.update({VM.format(host=host, name=name): exclusive for name in vms})
        return held

    def stages(arguments: Mapping[str, object]) -> Sequence[str]:
        return list(deploy.LINKS.get(deploy.stage_of(arguments), ()))

    return jobs.Plan(locks, stages)


def operation(made: jobs.Jobs, hosts: Callable[[], Awaitable[Sequence[str] | None]]) -> api.Operation:
    """names.DEPLOY as the service serves it: made's job-starting operation of the verb deploy, its host named
    (HOSTED) at the ask, the one --host gives, else the fleet's one host, and MANY where the fleet holds several;
    refused UNOPENED, UNHOSTED or UNKNOWN."""
    served = made.operation(names.DEPLOY, "deploy", plan(), {HOSTED: api.Own("value", _host), MANY: api.Own("flag")})

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        found = await hosts()
        if found is None:
            raise api.Refused(UNOPENED)
        named = given.get(HOST)
        if isinstance(named, str):
            if named not in found:
                raise api.Refused(UNKNOWN)
            host = named
        elif len(found) == 1:
            host = found[0]
        else:
            raise api.Refused(UNHOSTED if found else UNOPENED)
        own = {name: value for name, value in given.items() if name != MANY}
        return await served.handler({**own, HOSTED: host, **({MANY: True} if len(found) > 1 else {})}, caller)

    return dataclasses.replace(served, handler=asked, refusals={**served.refusals, **REFUSALS})


def _host(value: str) -> bool:
    return patterns.full("current_host", value)


@dataclasses.dataclass(frozen=True)
class Deploy:
    """The kind names.DEPLOY: engine/deploy.py's parsed, asked_of and walk, on the host opened opens for the run, the
    opt-in read by opted, an agent's job run as an agents' server's (starter mcp); its drawing, each line the run says
    and its end with its exit status the job's events; a stop the run's cancel, which waits for its shield."""

    opened: Open = unopened
    opted: Opted = unknown

    async def __call__(self, ctx: Context) -> str:
        from claude_vm.engine import deploy

        host = ctx.arguments.get(HOSTED)
        values = {name: value for name, value in ctx.arguments.items() if name not in (HOSTED, MANY)}
        if not isinstance(host, str) or not patterns.full("current_host", host):
            raise Failed(f"{ctx.method} takes the host the service named for it")
        with _said(ctx) as forward:
            refused = deploy.refusal(values)
            if refused is not None:
                return _ended(ctx, _refused(refused))
            words = values.get("set")
            try:
                read = deploy.parsed(values, words if isinstance(words, list) else ())
            except ValueError as error:
                return _ended(ctx, _refused(_error(error)))
            unset = _unset(read.words, ctx.agent)
            if unset is not None:
                return _ended(ctx, _refused(unset))
            try:
                opened = await self.opened(ctx, host, read.words)
            except _opening() as error:
                return _ended(ctx, _refused(_error(error)))
            ctx.register(opened.run.job)
            opened.run.job.listen(forward)
            with _closing(opened.host):
                return _ended(ctx, await self._walked(ctx, opened, values, read, ctx.arguments.get(MANY) is True))

    async def _walked(
        self, ctx: Context, opened: images.Opened, values: Mapping[str, object], read: Any, many: bool
    ) -> int:
        import asyncio

        from claude_vm.engine import deploy

        settings, name = opened.host.values, opened.host.name
        starter = "mcp" if ctx.agent else "terminal"
        try:
            asked = deploy.asked_of(
                values, read, settings, os.environ, listing=_unlisted, many=many, host_name=name, starter=starter
            )
        except deploy.Unread as unread:
            return _refused(unread.sentence)
        title = deploy.title_of(values, name, many)
        record = opened.run.job.read()
        began = record.get("started") if isinstance(record, dict) else None
        started = float(began) if isinstance(began, (int, float)) and not isinstance(began, bool) else None
        drawing = drawn.Drawing(deploy.drawn(asked, settings), title, name if many else "", asked.check, started)
        ctx.emit(drawn.DECLARED, None, "", **drawn.data(drawing))
        if read.repos and not asked.check and await self.opted(ctx):
            held = await _held(opened.host, asked.chosen, ctx.approved)
            if held is not None:
                return _refused(printer.said(HELD, {"name": held}))
        with contextlib.ExitStack() as hold:
            hold.enter_context(ctx.shielded())
            stop = asyncio.create_task(_stopped(ctx, opened.run, hold))
            try:
                return await deploy.walk(opened.run, opened.host, asked)
            except Exception as error:
                why = UNHANDLED.format(error=one_line(f"{type(error).__name__}: {error}", None))
                ctx.emit("end", None, why, outcome="failed", exit=EXITS["failed"])
                raise
            finally:
                stop.cancel()


def _unlisted(chosen: tuple[str, ...]) -> tuple[str, ...]:
    return ()


def _opening() -> tuple[type[Exception], ...]:
    """What opening a host refuses with, which a run at a computer says as one sentence (engine/deploy.py's deploy)."""
    from claude_vm.engine import fleet
    from claude_vm.fleet import overrides, paths, sealed

    return (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused)


def _error(error: Exception) -> str:
    return f"error: {one_line(str(error), None).removeprefix('error: ')}"


def _unset(words: Sequence[str], agent: bool) -> str | None:
    """The sentence that refuses a --set word: of a setting that chooses where a vault secret is sent (ROUTED), or, for
    an agent's job, of one the agents' settings (mcp/confirm.py's ALLOWED) do not hold; None for none."""
    from claude_vm.mcp.confirm import ALLOWED

    for word in words:
        name = word.partition("=")[0].strip()
        if name in ROUTED:
            return printer.said(ROUTING, {"name": name, "sent": ROUTED[name]})
        if agent and name not in ALLOWED:
            return printer.said(UNALLOWED, {"name": name})
    return None


def _refused(sentence: str) -> int:
    import sys

    print(sentence, file=sys.stderr)
    return EXITS["refused"]


def _ended(ctx: Context, status: int) -> str:
    """The run's end said as a run at a computer says it (runs/attached.py's), its exit status among its data: the
    job's outcome."""
    outcome = "succeeded" if status == 0 else "cancelled" if status == EXITS["cancelled"] else "failed"
    why = DONE if status == 0 else f"exit {status}"
    ctx.emit("end", None, why, outcome=outcome, exit=status)
    return outcome


async def _stopped(ctx: Context, run: Any, hold: contextlib.ExitStack) -> None:
    """A stop of the job made the run's cancel, the job's ladder held (hold) while the run's shield is up."""
    import asyncio

    await ctx.stopping.wait()
    run.cancelled.set()
    shielding = getattr(run, "shielding", None)
    while callable(shielding) and shielding():
        await asyncio.sleep(STEP)
    hold.close()


async def _held(host: Any, chosen: Sequence[str], approved: Sequence[str]) -> str | None:
    """The first VM of chosen the host's pools hold by now that no approval named, names taken as a run takes them (case
    and - and _ alike): its name; None for none."""
    import asyncio

    from claude_vm.engine import fleet

    found = await asyncio.to_thread(fleet.requested, host, change=False, addresses=False)
    holding, named = {_taken(name) for name in found.names}, {_taken(name) for name in approved}
    return next((name for name in chosen if _taken(name) in holding - named), None)


def _taken(name: str) -> str:
    return name.lower().replace("_", "-")


@contextlib.contextmanager
def _closing(host: Any) -> Generator[None]:
    with host:
        yield


class _Lines(io.TextIOBase):
    """A stream whose every whole line is a drawn.SAID event of its stream's name."""

    def __init__(self, emit: Callable[..., object], stream: str) -> None:
        self.emit, self.stream, self.left = emit, stream, ""

    @override
    def writable(self) -> bool:
        return True

    @override
    def write(self, text: str) -> int:
        lines = (self.left + text).split("\n")
        self.left = lines.pop()
        for each in lines:
            self.emit(drawn.SAID, None, each, stream=self.stream)
        return len(text)

    def rest(self) -> None:
        if self.left:
            self.emit(drawn.SAID, None, self.left, stream=self.stream)
            self.left = ""


@contextlib.contextmanager
def _said(ctx: Context) -> Generator[Callable[[Any], None]]:
    """Standard output and error the job's events while the verb runs, each line said once; the run's own events
    forwarded (the listener given), one writer at a time."""
    lock = threading.Lock()

    def emit(kind: str, machine: str | None, text: str, **data: object) -> None:
        with lock:
            ctx.emit(kind, machine, text, **data)

    def forward(event: Any) -> None:
        emit(event.kind, event.machine, event.text, **dict(event.data))

    out, err = _Lines(emit, drawn.STREAMS[0]), _Lines(emit, drawn.STREAMS[1])
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            yield forward
    finally:
        out.rest()
        err.rest()
