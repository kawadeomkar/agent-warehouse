"""The base's verbs as kinds of job (card L21a): names.DEPLOY runs engine/deploy.py's own reading and walk on the host
its job opens for the run, under the job's account, granted that host's change token, the vault's values a deploy
reads and the fleet key's signatures; its drawing, its words and its end carried as events (control/job/drawn.py), so
that its client says and exits what the run would at a computer (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import os
import threading
from collections.abc import Awaitable, Callable, Generator, Mapping, Sequence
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
VM: Final = "vm:{host}/{name}"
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
DONE: Final = "done"
UNHANDLED: Final = "an error the run did not handle: {error}"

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
    """What a deploy holds: its host's base template, shared as a clone holds it, exclusively for --only template, which
    may build it; and each VM it names, exclusively. Its stages, its links' (engine/deploy.py's LINKS)."""
    from claude_vm.engine import deploy, template

    def locks(arguments: Mapping[str, object]) -> jobs.Locks:
        host = arguments.get(HOSTED)
        if not isinstance(host, str):
            return {}
        stage = deploy.stage_of(arguments)
        held = {images.TEMPLATE.format(host=host): jobs.Mode.EXCLUSIVE if stage == template.STAGE else jobs.Mode.SHARED}
        named = arguments.get("names")
        for name in named if isinstance(named, list) and stage != template.STAGE else ():
            held[VM.format(host=host, name=_taken(str(name)))] = jobs.Mode.EXCLUSIVE
        return held

    def stages(arguments: Mapping[str, object]) -> Sequence[str]:
        return list(deploy.LINKS.get(deploy.stage_of(arguments), ()))

    return jobs.Plan(locks, stages)


def operation(made: jobs.Jobs, hosts: Callable[[], Awaitable[Sequence[str] | None]]) -> api.Operation:
    """names.DEPLOY as the service serves it: made's job-starting operation of the verb deploy, its host named
    (HOSTED) at the ask, the one --host gives, else the fleet's one host; refused UNOPENED, UNHOSTED or UNKNOWN."""
    served = made.operation(names.DEPLOY, "deploy", plan(), {HOSTED: api.Own("value", _host)})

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
        return await served.handler({**given, HOSTED: host}, caller)

    return dataclasses.replace(served, handler=asked, refusals={**served.refusals, **REFUSALS})


def _host(value: str) -> bool:
    return patterns.full("current_host", value)


@dataclasses.dataclass(frozen=True)
class Deploy:
    """The kind names.DEPLOY: engine/deploy.py's parsed, asked_of and walk, on the host opened opens for the run, the
    opt-in read by opted; its drawing, each line the run says and its end with its exit status the job's events."""

    opened: Open = unopened
    opted: Opted = unknown

    async def __call__(self, ctx: Context) -> str:
        from claude_vm.engine import deploy

        host = ctx.arguments.get(HOSTED)
        values = {name: value for name, value in ctx.arguments.items() if name != HOSTED}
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
                return _ended(ctx, _refused(f"error: {one_line(str(error), None).removeprefix('error: ')}"))
            opened = await self.opened(ctx, host, read.words)
            ctx.register(opened.run.job)
            opened.run.job.listen(forward)
            with _closing(opened.host):
                return _ended(ctx, await self._walked(ctx, opened, values, read))

    async def _walked(self, ctx: Context, opened: images.Opened, values: Mapping[str, object], read: Any) -> int:
        import asyncio

        from claude_vm.engine import deploy

        settings = opened.host.values
        try:
            asked = deploy.asked_of(values, read, settings, os.environ, listing=_unlisted, many=False, host_name="")
        except deploy.Unread as unread:
            return _refused(unread.sentence)
        title = deploy.title_of(values, opened.host.name, False)
        drawing = drawn.Drawing(deploy.drawn(asked, settings), title, "", asked.check)
        ctx.emit(drawn.DECLARED, None, "", **drawn.data(drawing))
        if read.repos and not asked.check and await self.opted(ctx):
            held = await _held(opened.host, asked.chosen, ctx.approved)
            if held is not None:
                return _refused(printer.said(HELD, {"name": held}))
        stop = asyncio.create_task(_stopped(ctx, opened.run))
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


async def _stopped(ctx: Context, run: Any) -> None:
    await ctx.stopping.wait()
    run.cancelled.set()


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
