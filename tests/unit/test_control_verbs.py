"""deploy asked of a controller (card L21a): its kind of job, lib/claude_vm/control/job/verbs.py, the base's own reading
and walk of engine/deploy.py on the host its job opens for the run; and its drawing at the client,
lib/claude_vm/control/client/remote.py's Drawer, by runs/live.py's view (docs/architecture/engine/11-control.md §16.11).

Against the base's own stand-ins of a deploy's links (tests/unit/test_aw_deploy.py's Links): a deploy run by the job
runner (control/job/main.py's Job) and drawn by the client says on standard output and error, and exits with, what
engine/deploy.py's deploy says at a computer with no terminal, a stop among them. A stop of the job is the run's first
Ctrl-C: the body ends itself, a thread handed stopping is woken, and a shield is waited out past the grace. A --set
takes only its verb's allow-list's settings (an agent's only its own), every other refused with why; --only ssh-config
is refused, as is --adopt, a listed machine as a computer refuses it and then any listed one, and the walk is asked to
write no machine's marker; the job's events are numbered one writer at a time. Under the GitHub App's opt-in, a first
list's --repos for a VM the fleet holds by the time the job runs is refused, unless the approval named it. The service
names the host at the ask; the locks are the base's; the grant is the host's token and the vault's values but the
Tailscale API's. A lock on a base template is said with its holder's kind. Any line the table of verbs takes, typed,
sent and decoded, is the one the verb's handler reads at a computer (a property).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import io
import itertools
import json
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import hypothesis
import pytest
from hypothesis import strategies as st
from test_aw_deploy import SETTINGS, Links, _ended
from test_aw_deploy import Run as LinksRun
from test_control_client import JOB, Fake, _asked
from test_control_client import _ended as _job_ended
from test_control_job import INVOCATION, UNIT, _events, _handed, _opened, _said
from test_control_job import _asked as _handshake
from test_control_keys import (
    AUDIT,
    HOST_UUID,
    SERVICE,
    _call,
    _code,
    _group,
    _kept,
    _ok,
    _redeemed,
    _unit,
    _unsealed,
)

from claude_vm.cli import before, habits, parse
from claude_vm.control import names
from claude_vm.control.client import remote, transport
from claude_vm.control.job import drawn, github, images, opening, verbs
from claude_vm.control.job import main as job_main
from claude_vm.control.keys import service, store
from claude_vm.control.service import api, approvals, attention, jobs
from claude_vm.engine import configure, create, deploy, fleet, golden, template
from claude_vm.fleet import overrides, paths, secrets
from claude_vm.runs import job as runs
from claude_vm.runs import live, view
from claude_vm.schema import check, patterns, printer, switches
from claude_vm.schema.words import EXITS, VERBS, Option

HOST = "pve"
ID = "2026121612000001"
PASSWORD = "a-password-for-the-vms"
NAMED = {**SETTINGS, "vm_default_name": "dev", golden.SETTING: False, "github_username": "someone"}
UNREAD = "the host pve could not be read: its token is not in the vault"


class Run(LinksRun):
    """The engine's run a deploy works under, as tests/unit/test_aw_deploy.py's, each event handed its listeners as
    runs/job.py hands it, at time 0, and read as a job's record is by a view."""

    def __init__(self, folder: str) -> None:
        super().__init__()
        self.folder, self.id = folder, folder.strip("/")
        self.stopping = threading.Event()

    def read(self) -> dict[str, object]:
        return {"started": 0.0}

    def heed(self, heeder: Callable[[], None]) -> None:
        """A clone's write heeded, as a run's (runs.Job.heed): this run records none."""

    def emit(self, kind: str, machine: str | None, text: str, **data: object) -> None:
        self.events.append((kind, machine, text, data))
        for listener in self.listeners:
            listener(runs.Event(0.0, kind, machine, text, dict(data)))


class Host(SimpleNamespace):
    """A host as a run opens it: its name, flag, settings and secrets; closed once the run is done with it."""

    closed = False

    def __enter__(self) -> Host:
        return self

    def __exit__(self, *raised: object) -> None:
        self.closed = True


def _host(**settings: object) -> Host:
    """A host opened in a job: its home handed no machines.yml, the settings files read where none is."""
    values = {name: SimpleNamespace(value=value, layer="") for name, value in {**NAMED, **settings}.items()}
    plain = paths.Home(Path("/nonexistent/l21a"), Path("/nonexistent/l21a/state"), Path("/nonexistent/key"), "variable")
    home = dataclasses.replace(plain, handed=paths.Handed("", "", "", functools.partial(overrides.read, plain)))
    return Host(name=HOST, host_flag="", values=values, secrets={}, home=home)


class Ctx:
    """A job's Context as a kind's work reads it, stood in: its method, arguments, approval's machines, whether an agent
    asked, its stop, the runs it registers and its events, numbered as the job's event file numbers them, at time 0."""

    def __init__(
        self,
        arguments: Mapping[str, object],
        approved: tuple[str, ...] = (),
        agent: bool = False,
        inputs: Mapping[str, object] | None = None,
    ) -> None:
        self.method, self.id = names.DEPLOY, ID
        self.arguments = {**arguments, verbs.HOSTED: HOST}
        self.approved, self.agent, self.inputs = approved, agent, inputs or {}
        self.files: Mapping[str, object] | None = None
        self.stopping = asyncio.Event()
        self.runs: list[object] = []
        self.events: list[dict[str, object]] = []

    def settings(self, host: str | None = None, machine: str | None = None) -> dict[str, object]:
        return dict(NAMED)

    def input(self, name: str) -> object:
        return self.inputs.get(name)

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        seq = len(self.events) + 1
        self.events.append({"seq": seq, "time": 0.0, "kind": kind, "machine": machine, "text": text, "data": data})
        return seq

    def register(self, run: object) -> None:
        self.runs.append(run)

    @contextlib.contextmanager
    def shielded(self) -> Iterator[None]:
        yield

    @contextlib.contextmanager
    def outlasted(self, holding: object) -> Iterator[None]:
        yield


def _opening(host: Host, run: object, refused: str | None = None) -> verbs.Open:
    async def opened(ctx: object, name: str, words: object) -> images.Opened:
        assert name == HOST
        if refused is not None:
            raise fleet.Refused(refused)
        return images.Opened(host, run, None)

    return opened


def _deploy(host: Host, run: object, refused: str | None = None, opted: verbs.Opted = verbs.unknown) -> verbs.Deploy:
    """A deploy kind that opens host for run (_opening), its job's home host's own: handed what host's home holds."""
    return verbs.Deploy(_opening(host, run, refused), opted, homed=lambda ctx: host.home)


def _homed(ctx: object) -> paths.Home:
    """The fleet's home of a job's own, handed no machines.yml (_host's)."""
    return _host().home


async def _on(ctx: object) -> bool:
    return True


async def _off(ctx: object) -> bool:
    return False


@contextlib.contextmanager
def _short() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="l21a-", dir="/tmp") as folder:
        yield Path(folder)


async def _job(
    folder: Path,
    arguments: Mapping[str, object],
    kind: verbs.Deploy,
    agent: bool,
    stop: Callable[[], Awaitable[bool]],
    grace: float = 10,
) -> list[dict[str, object]]:
    """kind run as the job runner runs a job asked with arguments (and AGENT where agent), its grace grace, stopped
    once stop returns where it says so: the job's events."""
    state, runtime = folder / "jobs", folder / "run"
    (state / JOB).mkdir(parents=True)
    runtime.mkdir()
    inputs = {"method": names.DEPLOY, "arguments": arguments, **({jobs.AGENT: True} if agent else {})}
    (state / JOB / jobs.INPUTS).write_text(json.dumps(inputs))
    service_end, connection = _handed()
    job = job_main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, account=os.getuid() + 1, work={names.DEPLOY: kind},
        grace=grace, control=str(folder / "cp"), home=str(folder / "home"), environ={},
    )  # fmt: skip
    where = _opened(state / JOB)
    try:
        running = asyncio.create_task(job.run())
        reader, writer, _, handed = await _handshake(service_end, where)
        job_main.close_all(handed)
        writer.write(job_main.framed({"grant": None}))
        assert await _said(reader) == {"redeemed": False}
        if await stop():
            writer.write(job_main.framed({"cancel": "a person"}))
            await writer.drain()
        assert await asyncio.wait_for(running, 10) == 0
        writer.close()
    finally:
        os.close(where)
    return _events(state / JOB)


def _at_the_controller(
    values: Mapping[str, object],
    host: Host,
    case: str,
    *,
    agent: bool = False,
    many: bool = False,
    refused: str = "",
    stop: threading.Event | None = None,
) -> tuple[int, str, str]:
    """values asked as a deploy job of the job runner, cancelled once stop is set where one is given, its events drawn
    by the client: the exit, out and err."""
    arguments = {**values, verbs.HOSTED: HOST, **({verbs.MANY: True} if many else {})}
    kind = _deploy(host, Run(f"/{case}-job"), refused or None)

    async def stopped() -> bool:
        while stop is not None and not stop.is_set():
            await asyncio.sleep(0.01)
        return stop is not None

    with _short() as folder:
        events = asyncio.run(_job(folder, arguments, kind, agent, stopped))
    out, err = io.StringIO(), io.StringIO()
    drawer = remote.Drawer(out, err, clock=lambda: 0.0, declaring=True)
    drawer.named = f"{case}-controller"
    for event in events:
        drawer.draw(event)
    drawer.close()
    assert drawer.exit is not None
    return drawer.exit, out.getvalue(), err.getvalue()


def _at_a_computer(
    monkeypatch: pytest.MonkeyPatch,
    folder: Path,
    values: Mapping[str, object],
    host: Host,
    case: str,
    *,
    agent: bool = False,
    many: bool = False,
    refused: str = "",
    stop: threading.Event | None = None,
    opens: deploy.Opening | None = None,
    layers: Any = None,
    words: Sequence[str] = (),
) -> tuple[int, str, str]:
    """values run by engine/deploy.py's deploy at a computer with no terminal (an agents' server's run where agent), its
    --set words, on host, given a first Ctrl-C once stop is set where one is given, the run ended as
    runs/attached.py ends it: the exit, standard output and error; by its repaired, the host opened by opens, where
    one is given, the settings read from layers alone (card L82)."""
    from claude_vm import runs as base
    from claude_vm.fleet import hosts
    from claude_vm.runs import ask, attached, detached, locks, textlog

    run = Run(f"/{case}-computer")
    run.detached_run, run.set = agent, tuple(words)  # type: ignore[attr-defined]
    rows = {"run_lock": "wait", "run_detached_limit": 0}
    settings = {**host.values, **{name: SimpleNamespace(value=value) for name, value in rows.items()}}
    home = paths.Home(folder, folder / "state", folder / "key", "variable")
    layout = SimpleNamespace(many=lambda: many, folders=lambda: [HOST, "other"] if many else [HOST])
    reached = SimpleNamespace(host=SimpleNamespace(name=HOST), notes=())

    def opening(*given: object, **more: object) -> Host:
        if refused:
            raise fleet.Refused(refused)
        return host

    def pressed() -> None:
        if stop is not None and stop.wait(5):
            run.cancelled.set()
            run.stopping.set()

    def ran(draft: object, body: Callable[[object], Awaitable[int]]) -> int:
        ctrl_c = threading.Thread(target=pressed)
        ctrl_c.start()
        try:
            status = asyncio.run(body(run))
        finally:
            ctrl_c.join()
        why = attached.DONE if not status else attached.BY_CTRL_C if status == EXITS["cancelled"] else f"exit {status}"
        outcome = "succeeded" if not status else "cancelled" if status == EXITS["cancelled"] else "failed"
        run.emit("end", None, why, outcome=outcome, exit=status)
        return status

    out, err = io.StringIO(), io.StringIO()
    with monkeypatch.context() as patch:
        for module, name, value in (
            (paths, "home", lambda root, environ: home),
            (hosts, "Layout", lambda home, environ: layout),
            (hosts, "reach", lambda layout, request: reached),
            (deploy.overrides, "resolve", lambda *given, **more: settings if more.get("layers") is layers else None),
            (ask, "terminal", lambda: None),
            (detached, "starter", lambda: {"kind": "mcp"}),
            (detached, "limit_of", lambda value: None),
            (locks, "policy_of", lambda value: None),
            (textlog, "logs", lambda *given, **more: None),
            (fleet, "key_ready", lambda *given: None),
            (fleet, "open_for_run", opening),
            (base, "Draft", lambda *given, **more: None),
            (base, "run", ran),
            (live, "Live", functools.partial(live.Live, clock=lambda: 0.0)),
        ):
            patch.setattr(module, name, value)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = deploy.deploy(run, **values) if opens is None else deploy.repaired(run, opens, layers, **values)
    return status, out.getvalue(), err.getvalue()


# The clock a run's view says, HH:MM: the summary's end and the header's start (runs/view.py's _head and _header).
CLOCK = re.compile(r"(?m)( · (?:started )?)[0-9]{2}:[0-9]{2}(?= ·|$)")


def _editorless(said: tuple[int, str, str], *, computer: bool = False) -> tuple[int, str, str]:
    """A deploy's exit and output, its lines unwrapped and the editor's clause of its first sentence cut, leaving out
    what a controller's job says otherwise by design (card L21a): the editor's stage a computer's declares, and the
    window a computer's opens where the job names the line that opens it at the person's computer."""

    def cut(text: str) -> str:
        flat = re.sub(r", and (?:opening|naming the line that opens) [^.…]*", "", " ".join(text.split()))
        return flat.replace(" · editor", "") if computer else flat

    return said[0], cut(said[1]), cut(said[2])


def unclocked(said: tuple[int, str, str]) -> tuple[int, str, str]:
    """A run's exit and output, the clock its view says made HH:MM: two runs of one ask say the same across a minute."""
    return said[0], CLOCK.sub(r"\1HH:MM", said[1]), CLOCK.sub(r"\1HH:MM", said[2])


def a_minute_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The clock runs/view.py says a minute on, as a run that ends in the next minute reads it."""
    later = SimpleNamespace(strftime=time.strftime, localtime=lambda at: time.localtime(at + 60))
    monkeypatch.setattr(view, "time", later)


CASES = {
    "two-vms": ({"names": ["alpha", "beta"]}, {}, {}, 0, {}),
    "configure-failed": ({"names": ["alpha"]}, {"alpha": _ended("alpha", "failed")}, {}, EXITS["failed"], {}),
    "only-configure": ({"names": ["alpha"], "only": "configure", "tags": "claude_code"}, {}, {}, 0, {}),
    "unnamed-repos": ({"names": ["alpha"], "repos": "app"}, {}, {"github_username": ""}, EXITS["refused"], {}),
    "remove-key-outside-configure": ({"names": ["alpha"], "remove_key": "SHA256:x"}, {}, {}, EXITS["refused"], {}),
    "an-agent-s": ({"names": ["alpha"]}, {}, {}, 0, {"agent": True}),
    "several-hosts": ({"names": ["alpha"]}, {}, {}, 0, {"many": True}),
    "refused-opening": ({"names": ["alpha"]}, {}, {}, EXITS["refused"], {"refused": UNREAD}),
    "stopped-in-configure": ({"names": ["alpha"]}, {}, {}, EXITS["cancelled"], {"stop": True}),
    "sized-beside-a-listed-one": ({"names": ["alpha", "pi"], "cores": 4}, {}, {}, EXITS["refused"], {"listed": "pi"}),
}
FIRST = next(iter(CASES))


def _listing(monkeypatch: pytest.MonkeyPatch, *listed: str) -> None:
    """fleet.listed as machines.yml listing listed would give it."""

    def found(home: object, names: Sequence[str] = (), *, vms: object = ()) -> tuple[object, ...]:
        return tuple(SimpleNamespace(name=name, kind=fleet.MACHINE) for name in names if name in listed)

    monkeypatch.setattr(fleet, "listed", found)


@pytest.mark.parametrize("case", list(CASES))
def test_a_deploy_job_drawn_at_its_client_says_and_exits_what_deploy_says_at_a_computer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str
) -> None:
    values, configures, settings, status, how = CASES[case]
    links = Links(monkeypatch, configures=configures)
    provisioned, plans = create.provisioned, []

    async def kept(ctx: object, host: object, chosen: object, plan: create.Plan, **more: object) -> object:
        plans.append(plan.made_by_agent)
        return await provisioned(ctx, host, chosen, plan, **more)

    monkeypatch.setattr(create, "provisioned", kept)
    configured = configure.configure
    given = {name: value for name, value in how.items() if name not in ("stop", "listed")}
    _listing(monkeypatch, *([str(how["listed"])] if how.get("listed") else []))
    stop = threading.Event()

    async def stopped(run: Run, host: object, chosen: object, plan: object, **more: object) -> object:
        stop.set()
        for _ in range(500):
            if run.cancelled.is_set():
                break
            await asyncio.sleep(0.01)
        return await configured(run, host, chosen, plan, **more)

    if how.get("stop"):
        monkeypatch.setattr(configure, "configure", stopped)
    with monkeypatch.context() as clock:
        if case == FIRST:
            a_minute_on(clock)
        there = _at_the_controller(values, _host(**settings), case, **given, stop=stop if how.get("stop") else None)
    # test: card L21a (finding 18), what ran: a controller's job opens no window, a stage that needs the person's
    # computer, where the computer's same deploy below may
    assert links.windows == [], links.windows
    stop.clear()
    here = _at_a_computer(
        monkeypatch, tmp_path, values, _host(**settings), case, **given, stop=stop if how.get("stop") else None
    )
    if how.get("refused"):
        # a computer opens its host once its view is up, which draws the summary; a job opens it before it can declare
        assert (there[0], there[1], there[2]) == (here[0], "", here[2]) and here[2] == f"error: {UNREAD}\n"
    else:
        assert _editorless(unclocked(there)) == _editorless(unclocked(here), computer=True)
    assert here[0] == status and (here[1] if status != EXITS["refused"] else here[2]), here
    assert plans == ([how.get("agent", False)] * 2 if plans else [])
    # test: review L6-1's H2, configure is told an agent's run, whose switches a VM a person made keeps not
    assert links.agents == [how.get("agent", False)] * len(links.agents)
    assert links.agents or status != 0
    assert (f" · {HOST}" in here[1]) == bool(how.get("many")), here[1]


# ------------------------------------------------- what a person types ----

# test: a --set of a setting a controller's job takes, and of one it refuses by verbs.DEPLOY_REFUSED.
ASSIGNED = ("vm_cores=8", "deploy_sign_in=false", "vm_user=someone")
# Each line's run has an ID of its own, as a run is drawn by one view.
TYPED = itertools.count()


def _option(option: Option) -> st.SearchStrategy[str]:
    """option typed, with any value its pattern holds; --host the one host the fleet has."""
    if option.kind == "counted":
        return st.integers(1, 3).map(lambda count: "-" + "v" * count)
    if option.kind == "flag":
        return st.just(f"--{option.long}")
    if option.field in ("set", "host"):
        return st.sampled_from(ASSIGNED if option.field == "set" else (HOST,)).map(f"--{option.long}={{}}".format)
    held = patterns.PATTERNS[str(option.pattern)]
    given = st.sampled_from(held.examples) | st.from_regex(held.text, fullmatch=True)
    return given.map(lambda value: f"--{option.long}={value}")


def _line(verb: str) -> st.SearchStrategy[list[str]]:
    names_ = st.lists(st.from_regex(patterns.PATTERNS["vm_name"].text, fullmatch=True), max_size=2)
    options = st.lists(st.sampled_from(check.options_of(VERBS[verb])), max_size=3, unique_by=lambda each: each.field)
    typed = options.flatmap(lambda chosen: st.tuples(*map(_option, chosen)))
    return st.tuples(names_, typed).map(lambda parts: [verb, *parts[0], *parts[1]])


async def _asked_of_the_service(verb: str, sent: Mapping[str, object]) -> dict[str, object]:
    """The arguments the service starts verb's job with, asked with sent over the wire: decoded, its host named."""

    async def echo(given: Mapping[str, object], caller: api.Caller) -> object:
        return dict(given)

    class Starts:
        def operation(self, method: str, name: str, plan: object, own: Mapping[str, api.Own]) -> api.Operation:
            return api.Operation(method, name, echo, own=own)

    async def hosts() -> list[str]:
        return [HOST]

    operation = verbs.operation(cast("Any", Starts()), hosts, verb)
    decoded = api._decode(operation, json.loads(json.dumps(sent)))
    return cast("dict[str, object]", await operation.handler(decoded, cast("Any", None)))


@hypothesis.settings(max_examples=150, suppress_health_check=[hypothesis.HealthCheck.function_scoped_fixture])
@hypothesis.given(typed=st.sampled_from(sorted(remote.JOBS)).flatmap(_line))
@hypothesis.example(typed=["deploy"])
@hypothesis.example(typed=["deploy", "--only=configure"])
@hypothesis.example(
    typed=["deploy", "a_b,c", "--cores=8", "--memory=16g", "--disk=1T", "--repos=app,lib", "--push=off", "-vv"]
)
@hypothesis.example(typed=["deploy", "alpha", "--start", "--take-over", "--set=vm_cores=8"])
@hypothesis.example(typed=["deploy", "alpha", "--tags=common,claude_code", "--check"])
@hypothesis.example(typed=["destroy", "alpha", "--confirm=alpha", "--take-over", "--set=destroy_release=false"])
def test_a_line_typed_at_a_client_runs_in_the_controller_s_job_as_it_would_at_a_computer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, typed: list[str]
) -> None:
    """The audit of 2026-12-24: each side of the command line and the controller was tested with values of its own. Any
    line the table of verbs takes (schema/words.py), typed through the real parser, sent as the client sends it and
    decoded as the service decodes it, gives the job what the verb's handler is called with at a computer; and a
    deploy's two readings of it ask one walk, or both refuse it, but for what the tables refuse a controller's job."""
    try:
        reading = parse.read(typed)
        row = VERBS[reading.verb]
        values, _ = habits.names(row, reading.values)
    except parse.Refused:
        return
    run, values = before.run_words(reading.before, values, {})
    own = {name: value for name, value in (("set", list(run.set)), ("verbosity", run.verbosity)) if value}
    called = {**{name: value for name, value in values.items() if name not in printer.HABITS_OWN}, **own}
    arguments = asyncio.run(_asked_of_the_service(row.name, remote.sent(row, run, values)))
    assert arguments == {**called, verbs.HOSTED: HOST}
    if row.name != names.DEPLOY:
        return
    asked: list[deploy.Asked] = []
    host = functools.partial(_host, vm_ssh_public_keys=[])

    async def walk(ctx: object, host: object, each: deploy.Asked) -> int:
        asks = {
            name: value for name, value in (each.plan.asked or {}).items() if name in called and name != "verbosity"
        }
        plan, configuring = (dataclasses.replace(one, asked=asks) for one in (each.plan, each.configuring))
        asked.append(dataclasses.replace(each, plan=plan, configuring=configuring, marking=False))
        return 0

    with monkeypatch.context() as patch:
        patch.setattr(deploy, "walk", walk)
        patch.setattr(fleet, "marked", lambda host: None)
        _listing(patch)
        status, _, said = _at_a_computer(patch, tmp_path, values, host(), f"typed-{next(TYPED)}", words=run.set)
        here = asked.copy()
        asked.clear()
        job = Ctx(arguments, inputs={approvals.APPROVAL: ID})
        ended = asyncio.run(_deploy(host(), Run("/typed-job"), opted=_off)(cast("Any", job)))
    given = [word.partition("=")[0] for word in run.set]
    if values.get("adopt") or values.get("only") == "ssh-config" or set(given) & set(verbs.DEPLOY_REFUSED):
        assert asked == [] and ended == "failed"
    else:
        assert asked == here and (ended == "succeeded") == (status == EXITS["done"]), (said, job.events)


def _stopped_walk(
    monkeypatch: pytest.MonkeyPatch, folder: Path, walked: Callable[..., Awaitable[int]], grace: float = 10
) -> list[dict[str, object]]:
    """walked run as a deploy job's walk on a base run's real ladder (runs/attached.py), the job cancelled once the
    walk calls its run's inside: the job's events."""
    from claude_vm.runs import attached, rundir

    inside = asyncio.Event()

    async def walk(run: attached.Context, host: object, asked: object) -> int:
        return await walked(run, inside)

    async def stop() -> bool:
        await asyncio.wait_for(inside.wait(), 5)
        return True

    monkeypatch.setattr(deploy, "walk", walk)
    base = runs.create(folder / "base", "deploy", "deploy alpha", HOST, ["alpha"], {"kind": "terminal"}, True)
    try:
        ladder = attached._Ladder(base)
        try:
            kind = _deploy(_host(), ladder.ctx)
            with _short() as short:
                return asyncio.run(_job(short, {"names": ["alpha"], verbs.HOSTED: HOST}, kind, False, stop, grace))
        finally:
            ladder.loop.close()
            rundir.remove(base)
    finally:
        runs.drop(base)


def _ends(events: list[dict[str, object]]) -> list[object]:
    return [event["data"] for event in events if event["kind"] == "end"]


CANCELLED = {"outcome": "cancelled", "exit": EXITS["cancelled"]}


@pytest.mark.parametrize("grace", [10, 0.05])
def test_a_stop_of_the_job_waits_for_the_run_s_shield_past_its_grace_and_the_walk_then_ends_itself(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, grace: float
) -> None:
    marks: list[str] = []

    async def walked(run: Any, inside: asyncio.Event) -> int:
        try:
            async with run.shield("a clone sent"):
                inside.set()
                while not run.cancelled.is_set():
                    await asyncio.sleep(0.01)
                await asyncio.sleep(0.1)
                marks.append("left")
            await asyncio.sleep(0.05)
            marks.append("ended")
        except asyncio.CancelledError:
            marks.append("cut")
            raise
        return EXITS["cancelled"]

    ends = _ends(_stopped_walk(monkeypatch, tmp_path, walked, grace))
    assert marks == ["left", "ended"] if grace > 1 else marks[0] == "left", (marks, ends)
    assert ends[0] == CANCELLED if grace > 1 else ends[0]["outcome"] == "cancelled", ends  # type: ignore[index]


def test_a_stop_of_the_job_outside_a_shield_is_a_first_ctrl_c_and_a_thread_handed_stopping_is_woken(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from claude_vm.engine import report

    marks: list[object] = []

    async def walked(run: Any, inside: asyncio.Event) -> int:
        inside.set()
        woken = await asyncio.to_thread(run.stopping.wait, 5)
        marks.append(("woken", woken, run.cancelled.is_set()))
        await asyncio.to_thread(time.sleep, 0.1)
        report.say(run, None, "template", "the build VM may be left: alpha-build", "")
        return EXITS["cancelled"]

    began = time.monotonic()
    events = _stopped_walk(monkeypatch, tmp_path, walked)
    said = [event["text"] for event in events if event["kind"] not in ("end", drawn.DECLARED)]
    assert marks == [("woken", True, True)] and time.monotonic() - began < 4, marks
    assert any("may be left" in str(text) for text in said) and _ends(events)[0] == CANCELLED, events


ASKED_FOR = (
    "vm_ssh_options",
    "ssh_executable",
    "ssh_identity_file",
    "claude_ssh_options",
    "claude_ssh_identity_file",
    *verbs.ROUTED,
)


@pytest.mark.parametrize("name", ["vm_ssh_options"])
def test_a_set_at_a_controller_of_a_setting_off_the_allow_list_is_refused_with_why_before_the_host_is_opened(
    name: str,
) -> None:
    opened: list[str] = []

    async def opening(ctx: object, host: str, words: object) -> images.Opened:
        opened.append(host)
        raise AssertionError("opened")

    ctx = Ctx({"names": ["alpha"], "set": [f"{name}=ProxyCommand=sh -c true"]})
    assert asyncio.run(verbs.Deploy(opening, homed=_homed)(ctx)) == "failed"  # type: ignore[arg-type]
    said = [event["text"] for event in ctx.events if event["kind"] == drawn.SAID]
    assert opened == [] and ctx.events[-1]["data"]["exit"] == EXITS["refused"]
    assert said == [verbs.UNSET.format(name=name, why=verbs.REFUSED[names.DEPLOY][name])]
    assert name not in verbs.SETTABLE[names.DEPLOY]


def test_every_setting_is_on_the_allow_list_or_refused_with_its_reason_and_an_agent_s_list_is_no_more() -> None:
    from claude_vm.fleet import registry
    from claude_vm.mcp.confirm import ALLOWED

    rows = {row.name for row in registry.rows() if not row.secret}
    assert set(verbs.SETTABLE) == set(verbs.REFUSED) == {names.DEPLOY, names.DESTROY}
    for verb, settable in verbs.SETTABLE.items():
        refused = verbs.REFUSED[verb]
        assert settable.isdisjoint(refused), (verb, settable & set(refused))
        listed = settable | set(refused)
        assert rows == listed, (verb, rows - listed, listed - rows)
        assert all(refused.values()) and set(verbs.ROUTED) | set(ASKED_FOR) <= set(refused)
    # An agent's switch-off list is settings a deploy takes at a controller and settings_set may change, but those for
    # a VM its run creates, which are neither.
    assert set(switches.NAMES) <= verbs.SETTABLE[names.DEPLOY] and set(switches.NAMES) <= set(ALLOWED)
    assert set(switches.CREATES) <= set(verbs.REFUSED[names.DEPLOY]) and set(switches.CREATES).isdisjoint(ALLOWED)
    unlisted = verbs.UNSET.format(name="vm_cores", why=verbs.UNKNOWN_SET)
    assert verbs._unset(["vm_cores=4"], False, "a verb with no list") == unlisted
    assert verbs._unset(["vm_cores=4"], False, names.DEPLOY) is None


def test_an_agent_s_job_gives_by_set_only_a_setting_of_the_switch_off_list_switched_off() -> None:
    opened: list[tuple[bool, object]] = []

    async def opening(ctx: Ctx, host: str, words: object) -> images.Opened:
        opened.append((ctx.agent, words))
        raise fleet.Refused("opened")

    asked = [
        (True, "deploy_code=false"),
        (True, "vpn=none"),
        (False, "github_projects_depth=1"),
        (False, "deploy_code=true"),
        (True, "github_projects_depth=1"),
        # A setting of settings_set's list, and one of the switch-off list at another value, its default among them.
        (True, "vm_cores=4"),
        (True, "deploy_code=true"),
        (True, "deploy_code=no"),
        (True, "vpn=tailscale"),
        (False, "vpn=none"),
    ]
    said = []
    for agent, word in asked:
        ctx = Ctx({"names": ["alpha"], "set": [word]}, agent=agent)
        asyncio.run(verbs.Deploy(opening, homed=_homed)(ctx))  # type: ignore[arg-type]
        said += [event["text"] for event in ctx.events if event["kind"] == drawn.SAID and "--set" in event["text"]]
    assert opened == [(agent, (word,)) for agent, word in asked[:4]]
    unallowed = ("github_projects_depth", "vm_cores", "deploy_code", "deploy_code")
    refused = verbs.UNSET.format(name="vpn", why=verbs.REFUSED[names.DEPLOY]["vpn"])
    assert said == [verbs.UNALLOWED.format(name=name, listed=switches.LISTED) for name in unallowed] + [refused] * 2


@pytest.mark.parametrize(
    ("asked", "sentence"), [({"only": "ssh-config"}, verbs.ALIASES), ({"adopt": True}, verbs.ADOPTING)]
)
def test_a_deploy_that_writes_the_asking_computer_s_aliases_or_a_machine_s_marker_is_refused_before_it_opens(
    asked: Mapping[str, object], sentence: str
) -> None:
    async def opening(ctx: object, host: str, words: object) -> images.Opened:
        raise AssertionError("opened")

    ctx = Ctx({"names": ["alpha"], **asked})
    assert asyncio.run(verbs.Deploy(opening, homed=_homed)(ctx)) == "failed"  # type: ignore[arg-type]
    said = [event["text"] for event in ctx.events if event["kind"] == drawn.SAID]
    assert said == [sentence] and ctx.events[-1]["data"]["exit"] == EXITS["refused"]


def _listed_said(*found: str, only: str | None = None) -> str:
    """verbs.LISTED for found, its line naming them (with --only only)."""
    return verbs._listed_said(list(found), only)


def test_a_deploy_job_walks_a_listed_machine_typed_and_refuses_one_it_did_not_type_before_it_declares(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L44c: a listed machine typed goes to the walk, as at a computer, whose listing hands it on; the default VM's
    name a listed machine, which no lock names, is refused by its line before the drawing."""
    walked: list[tuple[tuple[str, ...], tuple[str, ...]]] = []

    async def walk(run: object, host: object, asked: deploy.Asked) -> int:
        walked.append((tuple(asked.chosen), tuple(asked.machines)))
        return EXITS["done"]

    monkeypatch.setattr(deploy, "walk", walk)
    _listing(monkeypatch, "pi", "nas")
    ctx = Ctx({"names": ["alpha", "pi", "nas"]})
    assert asyncio.run(_deploy(_host(), Run("/listed-job"))(ctx)) == "succeeded"
    assert walked == [(("alpha", "pi", "nas"), ("pi", "nas"))], walked
    ctx = Ctx({"set": ["vm_default_name=pi"]})
    assert asyncio.run(_deploy(_host(), Run("/listed-job"))(ctx)) == "failed"
    said = [event["text"] for event in ctx.events if event["kind"] == drawn.SAID]
    assert said == [_listed_said("pi")], said
    assert [event["kind"] for event in ctx.events].count(drawn.DECLARED) == 0 and len(walked) == 1


def test_at_a_controller_a_deploy_job_reads_the_machines_yml_lists_from_the_text_handed_and_walks_those_typed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cards L46q, L58 and L44c: the job's home holds no machines.yml, so the text the service handed (paths.Handed,
    read by fleet.listed in its place) says which of the names a deploy chose are listed machines, in any case; a
    deploy typing them walks, one where the service could not read the file is refused with its sentence, one whose
    text the job holds to the file's shape refused by the reader's, and one naming none whose vm_default_name is a
    listed machine, or a configure naming none, refused (LISTED; review 670's H1, review 676's L2)."""
    walked: list[tuple[str, ...]] = []

    async def walk(run: object, host: object, asked: deploy.Asked) -> int:
        walked.append(tuple(asked.chosen))
        return EXITS["done"]

    monkeypatch.setattr(deploy, "walk", walk)
    listed = "pi:\n  address: 192.0.2.40\n  user: me\nnas:\n  address: 192.0.2.41\n  user: me\n"
    unread = "machines.yml is not UTF-8 text: the machines are not known"
    for names_given, text, unlisted, end, line in [
        (["alpha", "PI"], listed, "", "succeeded", None),
        (["alpha"], listed, "", "succeeded", None),
        (["alpha"], "", unread, "failed", f"error: {unread}"),
        (["alpha"], "pi: [\n", "", "failed", "machines.yml"),
        ([], "dev:\n  address: 192.0.2.42\n  user: me\n", "", "failed", _listed_said("dev")),
    ]:
        host, plain = _host(), paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
        handed = paths.Handed(text, unlisted, "", functools.partial(overrides.read, plain))
        host.home = dataclasses.replace(plain, handed=handed)
        ctx = Ctx({"names": names_given})
        assert asyncio.run(_deploy(host, Run("/listed-job"))(ctx)) == end
        said = [event["text"] for event in ctx.events if event["kind"] == drawn.SAID]
        assert any(line in one for one in said) if line else not any("machines.yml" in one for one in said), said
    assert len(walked) == 2 and not (tmp_path / "fleet" / "machines.yml").exists()
    # Review 670's H1 and L1: --only provision with no name takes the default VM's too; a home handed nothing refuses.
    dev = "dev:\n  address: 192.0.2.42\n  user: me\n"
    for asked, handed in (({"only": "provision"}, dev), ({"names": ["alpha"]}, None)):
        host, plain = _host(), paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
        given = None if handed is None else paths.Handed(handed, "", "", functools.partial(overrides.read, plain))
        host.home = dataclasses.replace(plain, handed=given)
        ctx = Ctx(asked)
        assert asyncio.run(_deploy(host, Run("/listed-job"))(ctx)) == "failed"
        said = [event["text"] for event in ctx.events if event["kind"] == drawn.SAID]
        line = _listed_said("dev") if handed else f"error: {opening.UNLISTED}"
        assert any(line in one for one in said), said
    assert len(walked) == 2
    # Review 676's H1: the walk is handed no listed machine by any route, a configure naming none included; a template's
    # stage reaches none.
    host = _host()
    host.home = dataclasses.replace(host.home, handed=dataclasses.replace(host.home.handed, machines=dev))
    with pytest.raises(deploy.Unread) as unread:
        verbs._listing(host.home, configure.STAGE)(())
    assert unread.value.sentence == _listed_said("dev", only=configure.STAGE)
    assert unread.value.sentence.endswith("nothing was run. aw deploy dev --only configure names it.")
    assert verbs._listing(host.home, None)(("alpha", "DEV")) == ("dev",)
    assert verbs._listing(host.home, template.STAGE)(()) == () == verbs._listing(host.home, None)(("alpha",))


def test_a_deploy_job_s_walk_is_asked_to_write_no_machine_s_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    # Card L20e: and with no terminal, so the walk's adopting takes each machine's run lock without waiting for it.
    marking: list[tuple[bool, bool]] = []

    async def walked(run: object, host: object, asked: deploy.Asked) -> int:
        marking.append((asked.marking, asked.terminal))
        return EXITS["done"]

    monkeypatch.setattr(deploy, "walk", walked)
    ctx = Ctx({"names": ["alpha"]})
    assert asyncio.run(_deploy(_host(), Run("/marking-job"))(ctx)) == "succeeded"
    assert marking == [(False, False)] and deploy.Asked.marking is True


def test_the_job_s_events_are_numbered_one_writer_at_a_time_whichever_thread_writes(tmp_path: Path) -> None:
    folder = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        events = job_main.Events.opened(folder)
    finally:
        os.close(folder)
    ctx = SimpleNamespace(emit=events.add)

    def printing() -> None:
        for each in range(1500):
            print(f"line {each}")

    try:
        with verbs._said(ctx):  # type: ignore[arg-type]
            threads = [threading.Thread(target=printing) for _ in range(2)]
            for thread in threads:
                thread.start()
            for each in range(1500):
                events.add("job.own", None, f"own {each}")
            for thread in threads:
                thread.join()
    finally:
        os.close(events.handle)
    seqs = [json.loads(line)["seq"] for line in (tmp_path / jobs.EVENTS).read_text().splitlines() if line]
    assert seqs == list(range(1, 4501))


UNSEEN = {"beta": {"vmid": 4011, "node": "pve", "source": 9000, "upid": "", "at": 1.0}}


def test_a_failed_deploy_job_s_record_keeps_its_failed_task_s_message_once_its_runtime_folder_is_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """X17 (card L21f): a layer-1 run's own folder is in the job's runtime directory, which goes with its unit; the
    record in the job's folder keeps each machine's last end, the failed task's sentence in the base's words, each
    clone its runs sent that none saw end and each name they sent one for, none where a job refused before any run."""
    Links(monkeypatch)
    said = configure.TASK_FAILED.format(name="alpha", task="Upgrade the packages", message="E: Could not get lock")

    class Named(Run):
        def read(self) -> dict[str, object]:
            named = {"machines": ["id-alpha"], "names": {"id-alpha": "alpha"}}
            return {"started": 0.0, **named, "cloning": UNSEEN, "sent": ["gamma"]}

    async def failing(run: Run, host: object, chosen: object, plan: object, **more: object) -> object:
        run.emit("stage", "id-alpha", "configure")
        run.emit("end", "id-alpha", said, outcome="failed")
        return (_ended("alpha", "failed"),)

    async def unstopped() -> bool:
        return False

    monkeypatch.setattr(configure, "configure", failing)
    kind = _deploy(_host(), Named("/failed-job"))
    with _short() as folder:
        asyncio.run(_job(folder, {"names": ["alpha"], verbs.HOSTED: HOST}, kind, False, unstopped))
        shutil.rmtree(folder / "run")
        record = json.loads((folder / "jobs" / JOB / runs.RECORD).read_text())
    with _short() as folder:
        adopting = {"names": ["alpha"], verbs.HOSTED: HOST, "adopt": True}
        asyncio.run(_job(folder, adopting, kind, False, unstopped))
        refused = json.loads((folder / "jobs" / JOB / runs.RECORD).read_text())
    assert record["outcome"] == "failed"
    assert record["machine_outcomes"] == {"id-alpha": {"outcome": "failed", "stage": "configure", "why": said}}
    assert (record["machines"], record["making"], record["names"]) == (["id-alpha"], {}, {"id-alpha": "alpha"})
    assert (record["cloning"], record["sent"]) == (UNSEEN, ["gamma"])
    assert refused["outcome"] == "failed" and "machine_outcomes" not in refused
    assert (refused["cloning"], refused["sent"], refused["names"]) == ({}, [], {})


def test_a_job_whose_run_s_record_lacks_a_word_of_its_clones_writes_none_of_them() -> None:
    """Review 598's M1: a run's record unread (its read gives {}) or with no `cloning` or no `sent` makes the job's
    record name no clone, so that its close frees nothing; whole records' are merged, each name once."""
    whole = {"cloning": UNSEEN, "sent": ["gamma"], "names": {"id-alpha": "alpha"}}
    merged = job_main._runs_named([whole, {"cloning": {}, "sent": ["gamma", "delta"], "names": {}}])
    assert (merged["cloning"], merged["sent"]) == (UNSEEN, ["gamma", "delta"])
    assert jobs.cloned(merged) == {"alpha", "beta", "gamma", "delta"}
    for lacking in ({}, {"cloning": {}, "names": {}}, {"sent": [], "names": {}}, {"cloning": [], "sent": []}):
        named = job_main._runs_named([whole, lacking])
        assert "cloning" not in named and "sent" not in named and named["names"] == {"id-alpha": "alpha"}
        assert jobs.cloned(named) is None


def test_with_no_reach_deploy_destroy_and_the_images_open_hosts_from_what_the_service_handed() -> None:
    """Review 661's H1 and cards L58, L46r: production's deploy and destroy open their host through opening.Fleet, its
    name guards reading what the service handed (tests/unit/test_control_opening.py), a deploy's opt-in asked of the
    service as it runs; the images' kinds open their hosts through opening.Fleet; verbs.unopened is a default alone."""
    worked = job_main.WORK[names.DESTROY]
    assert isinstance(worked, verbs.Destroy) and isinstance(getattr(worked.opened, "__self__", None), opening.Fleet)
    with pytest.raises(verbs.Failed, match="no host is opened for a run from a job yet"):
        asyncio.run(verbs.unopened(Ctx({"names": ["alpha"]}), HOST, ()))  # type: ignore[arg-type]
    deploying = job_main.WORK[names.DEPLOY]
    assert isinstance(deploying, verbs.Deploy)
    assert isinstance(getattr(deploying.opened, "__self__", None), opening.Fleet)
    assert deploying.opted is github.opted_now
    kinds = (
        (names.BUILD_IMAGES, images.Build),
        (names.COLLECT_IMAGES, images.Collect),
        (names.READ_POOLS, images.Pools),
    )
    for kind, made in kinds:
        worked = job_main.WORK[kind]
        assert isinstance(worked, made) and isinstance(getattr(worked.hosts, "__self__", None), opening.Fleet)


HELD = verbs.HELD.format(name="alpha")


@pytest.mark.parametrize(
    ("opted", "approved", "status"),
    [(True, (), EXITS["refused"]), (True, ("alpha",), 0), (False, (), 0)],
)
def test_under_the_opt_in_a_first_list_for_a_vm_held_by_now_is_refused_unless_the_approval_named_it(
    monkeypatch, opted, approved, status
) -> None:
    from claude_vm.engine import fleet

    Links(monkeypatch)
    links = fleet.requested

    def requested(*given: object, **reading: object) -> object:
        if reading == {"change": False, "addresses": False}:
            return SimpleNamespace(names=("Alpha", "other"))
        return links(*given, **reading)

    monkeypatch.setattr(fleet, "requested", requested)

    async def opt(ctx: object) -> bool:
        return opted

    ctx = Ctx({"names": ["alpha"], "repos": "app"}, approved=approved)
    asyncio.run(_deploy(_host(), Run("/held-job"), opted=opt)(ctx))  # type: ignore[arg-type]
    said = [event["text"] for event in ctx.events if event["kind"] == drawn.SAID]
    assert ctx.events[-1]["data"]["exit"] == status
    assert (HELD in said) == (status != 0)


STOPPED = verbs.STOPPED.format(name="alpha")


FORCED = {"set": ["proxmox_vm_force_update=true"]}


@pytest.mark.parametrize(
    ("running", "approval", "asked", "status", "starts"),
    [
        (False, None, {"start": True}, EXITS["refused"], None),
        (True, None, {"start": True}, 0, (False, False, True)),
        (False, "a" * 32, {"start": True}, 0, (True, True, False)),
        (False, None, {"start": True, "check": True}, 0, (True, True, False)),
        (False, None, FORCED, 0, (False, False, True)),
    ],
)
def test_a_start_let_in_unapproved_because_its_vm_ran_is_refused_where_the_vm_runs_no_longer(
    monkeypatch, running, approval, asked, status, starts
) -> None:
    """L46g's run-time check (card L59c): a deploy --start each VM of which ran at the ask waits for no approval, so
    the job, let in with none, reads its VMs again as it runs and refuses one no longer running, by its name exactly;
    walked, it is handed no start and keeps stopped VMs stopped (review 685's H1 and M1: a VM stopped after the read, a
    repair), as an approval's or a --check's is not. A fleet holds no two VMs whose names differ only in case (card
    L37's ruling, finding 17: fleet.CASED), so the read holds alpha alone."""
    from claude_vm.control.job import status_read
    from claude_vm.control.service import approvals
    from claude_vm.engine import deploy, fleet

    walks: list[deploy.Asked] = []
    walked = fleet.requested

    async def walk(run: object, host: object, asked: deploy.Asked) -> int:
        walks.append(asked)
        return 0

    monkeypatch.setattr(deploy, "walk", walk)

    def requested(*given: object, **reading: object) -> object:
        if reading == {"change": False, "addresses": False}:
            vms = (SimpleNamespace(name="alpha", running=running),)
            return SimpleNamespace(targets=vms)
        return walked(*given, **reading)

    monkeypatch.setattr(fleet, "requested", requested)
    inputs = {} if approval is None else {approvals.APPROVAL: approval}
    ctx = Ctx({"names": ["alpha"], **asked}, inputs=inputs)
    asyncio.run(_deploy(_host(), Run("/started-job"))(ctx))  # type: ignore[arg-type]
    said = [event["text"] for event in ctx.events if event["kind"] == drawn.SAID]
    assert ctx.events[-1]["data"]["exit"] == status
    assert (STOPPED in said) == (status != 0)
    handed = [(each.plan.start, each.configuring.start, each.plan.kept_stopped) for each in walks]
    assert handed == ([] if starts is None else [starts])
    # test: review 688's L2, the live view draws configure's start only where the walk is handed it
    [declared] = [event["data"] for event in ctx.events if event["kind"] == drawn.DECLARED]
    stages = cast("list[dict[str, Any]]", declared["stages"])
    steps = [step["key"] for stage in stages if stage["key"] == configure.STAGE for step in stage["steps"]]
    assert ("start" in steps) == (starts is not None and starts[1] and not asked.get("check"))
    # test: card L21a (L43's fourth round), a controller's job declares no editor's stage
    assert "editor" not in [stage["key"] for stage in stages], stages
    # test: review 685's L1 and card L21k, the way on waits for the read the job's end starts, never the period
    assert "status read starts as this job ends and finds it stopped" in STOPPED and "half a minute" in STOPPED
    assert f"every {status_read.PERIOD // 60} minutes" not in STOPPED and "15" not in STOPPED


def test_the_job_s_approved_machines_and_its_agent_are_what_its_inputs_carry(tmp_path: Path) -> None:
    said = []
    for agent in ({jobs.AGENT: True}, {}):
        folder = tmp_path / f"job{len(said)}"
        folder.mkdir()
        machines = [{"name": "alpha", "identity": "i", "vmid": 101}]
        inputs = {"method": names.DEPLOY, "arguments": {}, "machines": machines, **agent}
        (folder / jobs.INPUTS).write_text(json.dumps(inputs))
        handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        held = job_main.Job(None, "unit", invocation="0" * 32, runtime=tmp_path, account=os.getuid() + 1)  # type: ignore[arg-type]
        try:
            held._named({"id": ID}, [handle])
            said.append((job_main.Context(held).approved, job_main.Context(held).agent))
        finally:
            os.close(handle)
    assert said == [(("alpha",), True), (("alpha",), False)]


# ------------------------------------------------------------------ the service ----


class Made:
    """jobs.Jobs's making of an operation, stood in: its handler answers what it was given."""

    def operation(self, method: str, verb: str, plan: jobs.Plan, own: Mapping[str, api.Own]) -> api.Operation:
        async def echo(given: Mapping[str, object], caller: api.Caller) -> object:
            return dict(given)

        self.plan = plan
        return api.Operation(method, verb, echo, own={**own, jobs.REQUEST_ID: api.Own("value")})


@pytest.mark.parametrize(
    ("hosts", "given", "answer"),
    [
        (None, {}, "deploy.unopened"),
        ([], {}, "deploy.hostless"),
        (["lab"], {}, "lab"),
        (["lab", "nuc"], {}, "deploy.unhosted"),
        (["lab", "nuc"], {"host": "nuc"}, "nuc"),
        (["lab"], {"host": "nuc"}, "deploy.host_unknown"),
        (["lab"], {verbs.HOSTED: "nuc"}, "lab"),
    ],
)
def test_the_service_names_the_host_at_the_ask_and_refuses_where_it_cannot(hosts, given, answer) -> None:
    async def listed() -> list[str] | None:
        return hosts

    served = api.Api("3.1.0", (verbs.operation(Made(), listed),))  # type: ignore[arg-type]
    caller = api.Caller(frozenset({names.DEPLOY}))
    reply = asyncio.run(served.dispatch(api.Request(names.DEPLOY, {"names": ["alpha"], **given}), caller))
    if answer in verbs.refusals(names.DEPLOY):
        assert reply["error"]["data"] == {"code": answer}  # type: ignore[index]
    else:
        assert reply["result"][verbs.HOSTED] == answer  # type: ignore[index]
        assert reply["result"].get(verbs.MANY, False) is (len(hosts) > 1)  # type: ignore[index]


def _alone(hosts: list[str] | None) -> api.Api:
    """The deploy's operation over a fleet of hosts whose machines.yml lists pi alone, as the service serves it."""
    from claude_vm.ssh import runner

    async def found() -> list[str] | None:
        return hosts

    def listed(identity: str) -> dict[str, object] | None:
        return {"name": "pi"} if identity == runner.listed_identity("pi") else None

    return api.Api("3.1.0", (verbs.operation(Made(), found, listed=listed),))  # type: ignore[arg-type]


def test_a_deploy_of_listed_machines_alone_runs_on_no_host_and_one_naming_a_vm_with_none_is_refused_in_words() -> None:
    """L43's fourth round (L21a's gap): a deploy whose every typed name machines.yml lists runs on no Proxmox host
    (verbs.ALONE, the computer's fleet.LISTED) whatever hosts the fleet holds, never MANY, its locks each machine's row
    alone and its grant ALONE's; where the fleet holds no host, a name it does not
    list (a VM's, beside listed ones or not) is refused, said (deploy.hostless); no fleet at all stays unopened."""
    from claude_vm.ssh import runner

    pi = runner.listed_identity("pi")
    caller = api.Caller(frozenset({names.DEPLOY}))
    rows: list[tuple[list[str] | None, dict[str, object], object]] = [
        ([], {"names": ["pi"]}, verbs.ALONE),
        (["lab"], {"names": ["pi"]}, verbs.ALONE),
        (["lab", "nuc"], {"names": ["Pi"]}, verbs.ALONE),
        (["lab"], {"names": ["pi"], "host": "nuc"}, verbs.ALONE),
        (["lab"], {"names": ["pi"], "only": "configure"}, verbs.ALONE),
        (["lab"], {"names": ["pi", "alpha"]}, "lab"),
        ([], {"names": ["pi", "alpha"]}, "deploy.hostless"),
        ([], {"names": ["alpha"]}, "deploy.hostless"),
        (None, {"names": ["pi"]}, "deploy.unopened"),
    ]
    assert verbs.ALONE == fleet.LISTED
    for hosts, given, answer in rows:
        reply = asyncio.run(_alone(hosts).dispatch(api.Request(names.DEPLOY, given), caller))
        if answer in verbs.refusals(names.DEPLOY):
            assert reply["error"]["data"] == {"code": answer}, (given, reply)  # type: ignore[index]
            continue
        result = reply.get("result")
        assert isinstance(result, dict) and result[verbs.HOSTED] == answer, (hosts, given, reply)
        assert result.get(verbs.MANY, False) is (answer != verbs.ALONE and len(hosts or ()) > 1), (given, result)
        assert verbs.grant(names.DEPLOY, result) == (names.DEPLOY, answer)
        if answer == verbs.ALONE:
            assert dict(verbs.plan().locks(result)) == {f"machine:{pi}": jobs.Mode.EXCLUSIVE}, result
    said = verbs.refusals(names.DEPLOY)["deploy.hostless"].message
    assert said == verbs.HOSTLESS and "no Proxmox host" in said and "machines.yml" in said


@pytest.mark.anyio
async def test_the_grant_of_a_deploy_of_listed_machines_alone_holds_no_host_s_secret(tmp_path: Path) -> None:
    """L43's fourth round: the key holder opens the grant the service names for a deploy of listed machines alone in a
    fleet with a host (verbs.grant of the ask's arguments, ALONE) with the machine's identity, and it gives the fleet's
    own values and pi's host key, never the host's token or any host's other row."""
    from claude_vm.ssh import runner

    caller = api.Caller(frozenset({names.DEPLOY}))
    reply = await _alone(["lab"]).dispatch(api.Request(names.DEPLOY, {"names": ["pi"]}), caller)
    result = reply["result"]
    assert isinstance(result, dict)
    grant = verbs.grant(names.DEPLOY, result)
    assert grant is not None
    kind, target = grant
    holder = _unsealed(tmp_path / "keys")
    _kept(holder, {"token@lab": HOST_UUID, "vm_password": PASSWORD, "audit_token@lab": AUDIT})
    hosts = ",".join(verbs.reached({verbs.NAMED_MACHINES: result[verbs.NAMED_MACHINES]}))
    assert hosts == runner.listed_identity("pi")
    given = {"job_id": "job-1", "kind": kind, "target": target, "unit": _unit("job-1"), "hosts": hosts}
    opened = await _ok(holder, SERVICE, "grant.open", **given)
    peer = service.Peer(103, names.Role.JOB, _group("job-1"))
    await _ok(holder, peer, "grant.redeem", grant=opened["grant"])
    assert await _ok(holder, peer, "secret.get", name="vm_password") == {"value": PASSWORD, "version": 1}
    for entry in ("token@lab", "audit_token@lab", f"token@{target}"):
        assert _code(await _call(holder, peer, "secret.get", name=entry)) == "grant.refused", entry


def test_the_service_fixes_a_deploy_s_listed_machines_at_the_ask_and_refuses_a_caller_s_own() -> None:
    """Review 703's L2: the deploy's ask reads the copy once (listed, Fleet.listed) and fixes the listed identities it
    names in the job's arguments (NAMED_MACHINES), which its locks and inputs then read; none for --only ssh-config;
    a caller's own is refused."""
    from claude_vm.ssh import runner

    pi = runner.listed_identity("pi")

    async def hosts() -> list[str] | None:
        return ["lab"]

    def listed(identity: str) -> dict[str, object] | None:
        return {"name": "pi"} if identity == pi else None

    served = api.Api("3.1.0", (verbs.operation(Made(), hosts, listed=listed),))  # type: ignore[arg-type]
    caller = api.Caller(frozenset({names.DEPLOY}))
    for given, fixed in (({"names": ["alpha", "pi"]}, [pi]), ({"names": ["pi"], "only": "ssh-config"}, [])):
        reply = asyncio.run(served.dispatch(api.Request(names.DEPLOY, given), caller))
        result = reply.get("result")
        assert isinstance(result, dict) and result[verbs.NAMED_MACHINES] == fixed, reply
        tried = {**given, verbs.NAMED_MACHINES: ["agent-warehouse-machine-box"]}
        reply = asyncio.run(served.dispatch(api.Request(names.DEPLOY, tried), caller))
        assert reply["error"]["data"] == {"code": "deploy:unknown"}, reply  # type: ignore[index]


def _node(name: str, threads: int = 0, gibibytes: int = 0) -> dict[str, object]:
    """A node of Proxmox's /nodes listing, its figures read whole; none where it gives no threads (not read)."""
    figures = {"maxcpu": threads, "cpu": 0.5, "maxmem": gibibytes << 30, "mem": 1} if threads else {}
    return {"node": name, "status": "online", **figures}


def test_a_deploy_s_validate_only_says_its_host_s_room_and_refuses_a_size_no_node_could_ever_hold(tmp_path) -> None:
    """Card B5: a deploy's validate_only (main._sizing over verbs.operation) carries its host's room from the status
    read's newest documents, and is refused deploy.too_large, starting no job, where the node a new VM is made on
    (proxmox_node, pve by default) could never hold the size asked, or the host's vm_memory_mb where none is asked, as
    the job judges it; with no document, or that node unread, it refuses nothing."""
    from test_control_jobs import LAPTOP, StandIn, _audit, _put

    from claude_vm.control import layer
    from claude_vm.control.service import capacity, main
    from claude_vm.control.service import store as kept
    from claude_vm.status import model

    def documents_of(*nodes: dict[str, object]) -> dict[str, object]:
        listed = model.status_clean(model.status_capacity(list(nodes), [], "", ""))
        return {"hosts": {"lab": {"read_job": ID, "read_at": 1000.0, "report": {"capacity": listed}}}}

    read = documents_of(_node("pve", 16, 16), _node("n8", 8, 32))
    unread = documents_of(_node("pve"), _node("n8", 8, 32))
    most = {"code": capacity.TOO_LARGE, "host": "lab", "node": "pve", "threads": "16", "memory": str(16 << 30)}
    rows: list[tuple[dict[str, object], dict[str, object], dict[str, str] | None]] = [
        ({"cores": "4", "memory": "8G"}, read, None),
        ({"cores": "17", "memory": "8G"}, read, most),
        ({"cores": "4"}, read, most),
        ({"cores": "17", "memory": "64G"}, {"hosts": {}}, None),
        ({"cores": "16", "memory": "32G"}, read, most),
        ({"cores": "17", "memory": "64G"}, unread, None),
    ]
    given: dict[str, object] = {}

    async def hosts() -> list[str]:
        return ["lab"]

    async def documents() -> object:
        return given["documents"]

    async def sizes(host: str) -> Mapping[str, object]:
        return capacity.sized(layer.of(None, {"vm_memory_mb": 40 << 10}), host)

    async def run() -> list[tuple[dict[str, object], dict[str, object]]]:
        unit, said = StandIn(), []
        (tmp_path / "jobs").mkdir()
        async with await kept.Store.open(tmp_path / "store.sqlite") as opened:
            await opened.write(_put)
            made = jobs.Jobs(opened, unit, _audit, tmp_path / "jobs", 0.01)
            bare = api.Api("3.1.0", (verbs.operation(made, hosts),))  # type: ignore[arg-type]
            sized = main._sizing(verbs.operation(made, hosts), hosts, lambda identity: None, documents, sizes)
            served = api.Api("3.1.0", (sized,))
            for size, found, _ in rows:
                given["documents"] = found
                request = api.Request(names.DEPLOY, {"names": ["big"], jobs.VALIDATE_ONLY: True, **size})
                said.append((await served.dispatch(request, LAPTOP), await bare.dispatch(request, LAPTOP)))
            assert unit.started == [] and await opened.read(lambda c: c.execute("SELECT id FROM jobs").fetchall()) == []
            await made.aclose()
        return said

    answered = asyncio.run(run())
    for thread in threading.enumerate():
        if thread.name.startswith("store"):
            thread.join(5)
    for (wrapped, bare), (size, found, refused) in zip(answered, rows, strict=True):
        if refused is not None:
            assert wrapped["error"]["data"] == refused, size  # type: ignore[index]
            continue
        result, unwrapped = dict(wrapped["result"]), bare["result"]  # type: ignore[arg-type]
        room = result.pop(capacity.CAPACITY, None)
        assert result == unwrapped, size
        if found is read:
            assert isinstance(room, dict) and room["fits"] is True and room["node"] == "pve", room
            assert room["largest"] == {"threads": 16, "memory": 32 << 30} and room["threads"] == 24, room
            assert [node["node"] for node in room["nodes"]] == ["n8", "pve"] and room["read_at"] == 1000.0, room
        elif found is unread:
            assert isinstance(room, dict) and room["read"] is True, room
            assert room["fits"] is None and room["node"] is None, room
        else:
            assert room is None, size


def test_a_deploy_holds_its_host_s_vms_template_and_each_vm_it_names_as_the_base_does_and_its_grant_names_it() -> None:
    plan = verbs.plan()
    template, vms = images.TEMPLATE.format(host="lab"), verbs.VMS.format(host="lab")
    shared, exclusive = jobs.Mode.SHARED, jobs.Mode.EXCLUSIVE
    rows = [
        (
            {verbs.HOSTED: "lab", "names": ["Alpha", "b_c"]},
            {vms: shared, template: shared, "vm:lab/alpha": exclusive, "vm:lab/b-c": exclusive},
        ),
        ({verbs.HOSTED: "lab", "only": "template"}, {vms: exclusive, template: exclusive}),
        ({verbs.HOSTED: "lab"}, {vms: exclusive, template: shared}),
        ({verbs.HOSTED: "lab", "only": "configure"}, {vms: exclusive, template: shared}),
        ({verbs.HOSTED: "lab", "names": ["alpha"], "check": True}, {}),
        ({"names": ["alpha"]}, {}),
    ]
    assert [dict(plan.locks(given)) for given, _ in rows] == [locks for _, locks in rows]
    assert list(plan.stages({"only": "configure", "names": ["a"]})) == [configure.STAGE]
    assert list(plan.stages({})) == list(deploy.LINKS[None])
    assert verbs.grant(names.DEPLOY, {verbs.HOSTED: "nuc"}) == (names.DEPLOY, "nuc")
    assert [verbs.grant(names.DEPLOY, {}), verbs.grant(names.DEPLOY, {verbs.HOSTED: "-"})] == [None, None]
    assert verbs.grant(names.BUILD_IMAGES, {verbs.HOSTED: "lab"}) is None


def test_a_deploy_s_grant_is_opened_with_the_vms_it_names_as_the_service_read_them_alone() -> None:
    """Card L59: a deploy's inputs hold the VMs it names on its host as the service's newest read found them
    (Fleet.machines; a nameless deploy's default VM, as it reads it), and its grant is opened with their identities
    (verbs.reached), so host.key answers for those alone; a template's or aliases' stage reaches no VM it names and is
    handed none, --check the VMs it reads (review 683's M2), and the plan the service serves carries both; a destroy's
    is opened with the machines its approval names alone (verbs.APPROVED, card L46r)."""
    asked: list[Mapping[str, object]] = []

    async def machines(verb: str, arguments: Mapping[str, object]) -> list[SimpleNamespace]:
        assert verb == names.DEPLOY
        asked.append(arguments)
        return [SimpleNamespace(name=name, identity=_vm(name), vmid=_vmid(name)) for name in _named(arguments)]

    one, two = [_found("alpha")], [_found("beta"), _found("gamma")]
    cases = [({"names": ["beta", "gamma"]}, two), ({}, one), ({"only": "provision"}, one), ({"only": "configure"}, one)]
    cases += [({"only": "template"}, []), ({"only": deploy.ALIASES}, []), ({"check": True, "names": ["beta"]}, two[:1])]
    for arguments, found in cases:
        inputs = asyncio.run(verbs.named(machines, None, arguments))
        assert inputs == {verbs.NAMED_VMS: found, verbs.REPAIRS: []}, arguments
        assert verbs.reached(inputs) == tuple(each["identity"] for each in found)
    assert asked == [arguments for arguments, found in cases if found]
    # Card L59b, Q8: the repairs of its host's template the service's list holds, handed as lines, read back as items.
    waiting = attention.line("todo", "The base template on lab waits for a computer.", "aw deploy --only template")
    listed = [
        attention.Item(images.REPAIR, "lab", waiting),
        attention.Item(images.REPAIR, "nuc", waiting),
        attention.Item("job.failed", "lab", waiting),
    ]

    async def repairs() -> list[attention.Item]:
        return listed

    for arguments in ({verbs.HOSTED: "lab"}, {verbs.HOSTED: "lab", "only": "template"}):
        inputs = asyncio.run(verbs.named(machines, repairs, arguments))
        assert inputs[verbs.REPAIRS] == [waiting], inputs
    job = SimpleNamespace(inputs={verbs.REPAIRS: [waiting, "not a line"]})
    held = verbs.repairs_of(job_main.Context(job), "lab")  # type: ignore[arg-type]
    assert held == [attention.Item(images.REPAIR, "lab", waiting)]
    assert verbs.repairs_of(job_main.Context(SimpleNamespace(inputs={})), "lab") == []  # type: ignore[arg-type]
    planned: list[jobs.Plan] = []

    class Made:
        def operation(self, method: str, verb: str, plan: jobs.Plan, own: Mapping[str, api.Own]) -> api.Operation:
            planned.append(plan)
            return api.Operation(method, verb, lambda given, caller: given, own=dict(own))

    async def hosts() -> list[str]:
        return ["lab"]

    verbs.operation(Made(), hosts, machines=machines)  # type: ignore[arg-type]
    verbs.operation(Made(), hosts)  # type: ignore[arg-type]
    verbs.operation(Made(), hosts, names.DESTROY, machines=machines)  # type: ignore[arg-type]
    assert planned[0].reached is verbs.reached and planned[0].inputs is not None
    assert (planned[1].inputs, planned[1].reached, planned[2].inputs) == (None, None, None)
    approved = {verbs.APPROVED: two, verbs.NAMED_VMS: one}
    assert planned[2].reached is not None and planned[2].reached(approved) == (_vm("beta"), _vm("gamma"))
    assert asyncio.run(planned[0].inputs({"names": ["alpha"]})) == {verbs.NAMED_VMS: one, verbs.REPAIRS: []}


def _vm(name: str) -> str:
    return f"agent-warehouse-0b6c1d2e-3f40-4a5b-8c6d-{sum(map(ord, name)):012x}"


def _vmid(name: str) -> int:
    return 100 + sum(map(ord, name)) % 100


def _found(name: str) -> dict[str, object]:
    return {"name": name, "identity": _vm(name), "vmid": _vmid(name)}


def _named(arguments: Mapping[str, object]) -> list[str]:
    """The names a deploy's arguments name, as the service's Fleet.machines reads them: a nameless one's the default
    VM, its run's --set vm_default_name where it gives one, else alpha."""
    named = arguments.get("names")
    if isinstance(named, list) and named:
        return [str(name) for name in named]
    words = arguments.get("set")
    given = overrides.run_values(words if isinstance(words, list) else (), secrets=())
    default = given.get("vm_default_name")
    return [default if isinstance(default, str) and default else "alpha"]


def test_a_deploy_s_job_is_started_with_the_identities_of_the_vms_its_run_names_as_the_service_read_them(
    tmp_path: Path,
) -> None:
    """Review 683's M1: a deploy the service serves (verbs.operation with machines=) is started through Jobs.launch
    with the identities of the VMs its run names (hosts=, its grant's), each read as the service read it for the run's
    own arguments and host: a named deploy's, a nameless one's default VM, --check's, a --set default's; a template's
    stage none."""
    from test_control_jobs import LAPTOP, StandIn, _audit, _put

    from claude_vm.control.service import store as kept

    asked: list[tuple[str, object, object, object]] = []

    async def machines(verb: str, arguments: Mapping[str, object]) -> list[SimpleNamespace]:
        asked.append((verb, arguments.get("names"), arguments.get("check"), arguments.get(verbs.HOSTED)))
        return [SimpleNamespace(name=name, identity=_vm(name), vmid=_vmid(name)) for name in _named(arguments)]

    async def hosts() -> list[str]:
        return ["lab"]

    class Starting(StandIn):
        def __init__(self) -> None:
            super().__init__()
            self.hosts: dict[str, tuple[str, ...]] = {}

        async def start(
            self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
        ) -> None:
            self.hosts[job] = hosts
            await super().start(job, folder, method, arguments, hosts)

    cases = [
        {"names": ["beta", "gamma"]},
        {},
        {"check": True, "names": ["beta"]},
        {"set": ["vm_default_name=delta"]},
        {"only": "template"},
    ]

    async def run() -> list[tuple[str, ...]]:
        unit, started = Starting(), []
        (tmp_path / "jobs").mkdir()
        async with await kept.Store.open(tmp_path / "store.sqlite") as opened:
            await opened.write(_put)
            made = jobs.Jobs(opened, unit, _audit, tmp_path / "jobs", 0.01)
            served = api.Api("3.1.0", (verbs.operation(made, hosts, machines=machines),))  # type: ignore[arg-type]
            try:
                for n, arguments in enumerate(cases):
                    request = api.Request(names.DEPLOY, {"request_id": f"r{n}", **arguments})
                    reply = await served.dispatch(request, LAPTOP)
                    assert isinstance(reply.get("result"), dict), reply
                    job = str(reply["result"]["id"])  # type: ignore[index]
                    started.append(unit.hosts[job])
                    unit.end(job, "succeeded")
                    while await made.state(job) != "succeeded":
                        await asyncio.sleep(0.01)
            finally:
                await made.aclose()
        return started

    started = asyncio.run(run())
    assert started == [(_vm("beta"), _vm("gamma")), (_vm("alpha"),), (_vm("beta"),), (_vm("delta"),), ()]
    assert asked == [
        (names.DEPLOY, ["beta", "gamma"], None, "lab"),
        (names.DEPLOY, None, None, "lab"),
        (names.DEPLOY, ["beta"], True, "lab"),
        (names.DEPLOY, None, None, "lab"),
    ]


@pytest.mark.anyio
async def test_a_deploy_s_grant_gives_its_host_s_token_and_the_vault_s_values_and_refuses_each_other_by_name(
    tmp_path: Path,
) -> None:
    allowed = service.GRANTS[names.DEPLOY]
    api_rows = {"tailscale_api_token", "tailscale_oauth_client_id", "tailscale_oauth_client_secret"}
    rows = frozenset(row.name for row in secrets.ROWS) - api_rows | {store.HOP_KEY}
    managed = frozenset({store.MANAGED})
    assert allowed == service.Allowed(
        rows, agent=True, file=True, handed=True, settings=managed, listed=True, public=True, reader=True
    )
    holder = _unsealed(tmp_path / "keys")
    _kept(holder, {"token@lab": HOST_UUID, "token@nuc": HOST_UUID, "vm_password": PASSWORD, "audit_token@lab": AUDIT})
    peer = await _redeemed(holder, "job-1", names.DEPLOY)
    assert await _ok(holder, peer, "secret.get", name="token@lab") == {"value": HOST_UUID, "version": 1}
    assert await _ok(holder, peer, "secret.get", name="vm_password") == {"value": PASSWORD, "version": 1}
    refused = [
        ("secret.get", {"name": "token@nuc"}),
        ("secret.get", {"name": "audit_token@lab"}),
        ("secret.get", {"name": store.FLEET_KEY}),
        ("secret.get", {"name": store.GITHUB_LOGIN}),
        ("secret.get", {"name": "tailscale_api_token"}),
        ("secret.get", {"name": "tailscale_oauth_client_id"}),
        ("secret.get", {"name": "tailscale_oauth_client_secret"}),
        ("secret.put", {"name": "vm_password", "value": PASSWORD}),
        ("sign.jwt", {"name": store.GITHUB_APP_KEY, "issuer": "1"}),
        ("store.export", {}),
    ]
    for method, params in refused:
        assert _code(await _call(holder, peer, method, **params)) == "grant.refused", (method, params)


def test_a_lock_on_a_base_template_is_said_at_the_client_with_the_kind_of_the_job_that_holds_it(
    tmp_path: Path,
) -> None:
    message = "a lock the request takes is held by another run"
    for resource, kind, said in (
        ("template:lab", names.BUILD_IMAGES, f"job {JOB}, the golden image's build on lab, holds that host's base"),
        ("template:lab", names.DEPLOY, f"job {JOB}, a run of deploy, holds the base template of lab"),
        ("vm:lab/a", names.DEPLOY, f"{message} (job {JOB} holds it)"),
    ):
        held = transport.Answered("lock.held", message, {"holder": JOB, "resource": resource, "kind": kind})
        got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["a"]}, Fake([], answers={"deploy": held}))
        assert got == EXITS["refused"] and err.startswith("error: the controller refused aw deploy") and said in err


def test_a_run_s_declaration_goes_to_the_client_whole_and_one_that_is_not_one_is_drawn_as_lines() -> None:
    plan = configure.Plan()
    for declared in (deploy.declared(None, True, plan), deploy.declared(configure.STAGE, False, plan, check=True)):
        drawing = drawn.Drawing(declared, "aw deploy alpha", "lab", True, 12.5)
        assert drawn.read(drawn.data(drawing)) == drawing
    whole = drawn.data(drawn.Drawing(deploy.declared(None, True, plan), "aw deploy"))
    unsaid = {"key": "a", "label": "A", "steps": []}
    broken = [{**whole, "stages": []}, {**whole, "stages": [unsaid]}, {**whole, "check": "yes"}, {}]
    assert [drawn.read(given) for given in broken] == [None] * len(broken)
    out, err = io.StringIO(), io.StringIO()
    drawer = remote.Drawer(out, err, declaring=True)
    for event in (
        {"kind": drawn.DECLARED, "data": broken[0], "text": ""},
        {"kind": "job.started", "data": {}, "text": ""},
        {"kind": "step", "machine": "alpha", "data": {}, "text": "one"},
        {"kind": drawn.SAID, "data": {"stream": "stderr"}, "text": "error: said"},
        {"kind": "end", "machine": None, "data": {"outcome": "failed", "exit": 1}, "text": "exit 1"},
        {"kind": "end", "machine": None, "data": {"outcome": "failed"}, "text": "Its work ended: failed."},
        {"kind": drawn.SAID, "data": {"stream": "stderr"}, "text": "error: after"},
    ):
        drawer.draw(event)
    assert (out.getvalue(), err.getvalue(), drawer.exit) == ("step alpha: one\n", "error: said\n", 1)


# ----------------------------------------------------- the base template's repair offered at a computer (card L82) ----

REPAIR_WHY = "The base template on pve waits for a computer: the controller holds no root there."
REPAIR_LINE = {"level": "todo", "text": REPAIR_WHY, "command": "aw deploy --only template"}
REPAIR_FACTS = {"host": HOST, "text": REPAIR_WHY, "command": "aw deploy --only template"}
LAYERS = SimpleNamespace(name="the controller's layers")


def test_a_computer_s_deploy_is_offered_its_host_s_template_repair_first_and_another_device_s_goes_to_its_job() -> None:
    """The service refuses a computer's deploy whose ask says it can be offered (OFFER_CAN) and whose stage builds the
    template (the chain's, --only template; not listed machines alone) with verbs.REPAIR and the list's item for its
    host, undismissed and not made since its build; an ask that says left, an earlier release's ask (no OFFERED), an
    agent's and the page's go to the job, which says the line (images.said); made marks the item as the caller's
    (repaired) on an ask whose stage builds the template alone (review 719's L2)."""
    from claude_vm.ssh import runner

    async def hosts() -> list[str]:
        return [HOST, "nuc"]

    waiting = attention.Item(images.REPAIR, HOST, REPAIR_LINE, job="0000000000000002")
    listing = {"items": [attention.Item("job.failed", "nuc", {"text": "x"}), waiting]}
    made: list[tuple[str, str | None]] = []

    async def repairs() -> list[attention.Item]:
        return listing["items"]

    async def repaired(host: str, caller: api.Caller) -> bool:
        made.append((host, caller.device))
        return True

    def listed(identity: str) -> dict[str, object] | None:
        return {"name": "pi"} if identity == runner.listed_identity("pi") else None

    made_jobs: Any = Made()
    served = api.Api("3.1.0", (verbs.operation(made_jobs, hosts, repairs=repairs, listed=listed, repaired=repaired),))
    methods = frozenset({names.DEPLOY})
    computer = api.Caller(methods, role=names.Role.BRIDGE, device="laptop1")
    agent = api.Caller(methods, role=names.Role.BRIDGE, device="agents1", agent=True)
    page = api.Caller(methods, role=names.Role.SERVICE, device="phone1")
    code, can = f"{names.DEPLOY}.{verbs.REPAIR}", {verbs.OFFERED: verbs.OFFER_CAN}

    def asked(caller: api.Caller, given: Mapping[str, object]) -> dict[str, Any]:
        return asyncio.run(served.dispatch(api.Request(names.DEPLOY, {"host": HOST, **given}), caller))

    rows = [
        (computer, can, code),
        (computer, {**can, "only": "template"}, code),
        (computer, {**can, "names": ["alpha", "pi"]}, code),
        (computer, {**can, "names": ["pi"]}, None),
        (computer, {}, None),
        (computer, {verbs.OFFERED: verbs.OFFER_LEFT}, None),
        (computer, {**can, "check": True, "names": ["alpha"]}, None),
        (computer, {**can, "only": "configure"}, None),
        (computer, {**can, "host": "nuc"}, None),
        (agent, can, None),
        (page, can, None),
    ]
    for caller, given, answer in rows:
        reply = asked(caller, given)
        if answer is None:
            assert "result" in reply and verbs.OFFERED not in reply["result"], (given, reply)
        else:
            assert reply["error"]["data"] == {"code": answer, **REPAIR_FACTS}, (given, reply)
            assert reply["error"]["message"] == verbs.WAITS
    assert made == [] and "error" in asked(computer, {verbs.OFFERED: "yes"})
    said = {verbs.OFFERED: verbs.OFFER_MADE}
    for given in ({"check": True}, {"only": "configure"}, {"names": ["pi"]}):
        assert "result" in asked(computer, {**said, **given}) and made == [], given
    for caller, marked in ((agent, []), (page, []), (computer, [(HOST, "laptop1")])):
        assert "result" in asked(caller, said) and made == marked
    assert "result" in asked(computer, {**said, "only": "template"}) and made == [(HOST, "laptop1")] * 2
    for change in ({"dismissed_at": 1}, {"made_at": 1}):
        listing["items"] = [dataclasses.replace(waiting, **change)]
        assert "result" in asked(computer, can), change
    listing["items"] = [dataclasses.replace(waiting, job="0000000000000003")]
    assert asked(computer, can)["error"]["data"]["code"] == code
    assert (remote.OFFERED, remote.OFFER_CAN, remote.OFFER_LEFT, remote.OFFER_MADE) == (verbs.OFFERED, *verbs.OFFERS)


def test_a_deploy_offered_its_template_s_repair_runs_it_at_this_computer_and_is_then_asked_again(
    tmp_path: Path,
) -> None:
    """At the client, a deploy handed a repair (a computer's) is asked as one that can be offered (OFFER_CAN); one the
    controller answers with verbs.REPAIR hands its facts to the repair and is asked again with its answer (made or
    left), with a fresh request ID, and followed; an exit status the repair gives is the run's; an earlier release's
    controller, which does not take offered, is asked again without it; with no repair, the refusal is said."""
    offered = transport.Answered(f"{names.DEPLOY}.{verbs.REPAIR}", verbs.WAITS, REPAIR_FACTS)
    unknown = transport.Answered(f"{names.DEPLOY}:unknown", "an argument the method does not take", {})
    started = {"id": JOB, "state": "running"}
    made, left = remote.OFFER_MADE, remote.OFFER_LEFT
    for gives, status, asks in ((made, EXITS["done"], 2), (left, EXITS["done"], 2), (1, 1, 1)):
        ran: list[dict[str, str]] = []

        def repair(given: Mapping[str, str], gives: int | str = gives, ran: list[dict[str, str]] = ran) -> int | str:
            ran.append(dict(given))
            return gives

        session = Fake([_job_ended("succeeded")], answers={"deploy": [offered, started]})
        got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, session, repair=repair)
        calls = [params for method, params in session.calls if method == names.DEPLOY]
        assert (got, ran, len(calls)) == (status, [REPAIR_FACTS], asks), err
        assert calls[0][verbs.OFFERED] == remote.OFFER_CAN
        if asks == 2:
            assert calls[1][verbs.OFFERED] == gives, calls
            assert calls[0][remote.REQUEST_ID] != calls[1][remote.REQUEST_ID]
    session = Fake([_job_ended("succeeded")], answers={"deploy": [unknown, started]})
    got, _, err, _ = _asked(tmp_path, "deploy", {}, session, repair=lambda given: pytest.fail("offered"))
    calls = [params for method, params in session.calls if method == names.DEPLOY]
    assert got == EXITS["done"] and [verbs.OFFERED in each for each in calls] == [True, False], err
    session = Fake([], answers={"deploy": offered})
    got, _, err, _ = _asked(tmp_path, "deploy", {}, session)
    assert (got, err) == (EXITS["refused"], f"error: the controller refused aw deploy: {verbs.WAITS}\n")
    assert [verbs.OFFERED in params for method, params in session.calls if method == names.DEPLOY] == [False]


def test_a_repair_s_deploy_opens_its_host_by_the_opening_it_is_handed_and_runs_the_template_stage_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """deploy.repaired, deploy --only template handed an opening (the client's repair) and layers, reads its settings
    from those layers, opens its host by the opening, never the vault's (open_for_run, which refuses here), and runs
    the template stage on that host; an opening that gives none (the administrator's login left) skips the stage,
    nothing built, and ends done, so the deploy is asked as it is."""
    host, ensured, opened = _host(), [], []

    async def ensure(ctx: object, on: object, settings: object, *, terminal: bool, **more: object) -> None:
        ensured.append(on)

    monkeypatch.setattr(template, "ensure", ensure)
    for case, gives in (("built", host), ("left", None)):

        async def opening(ctx: object, home: object, reached: Any, *more: object, gives: object = gives) -> object:
            opened.append(reached.host.name)
            return gives

        status, _, err = _at_a_computer(
            monkeypatch,
            tmp_path,
            {"host": HOST},
            host,
            case,
            refused="the vault was read",
            opens=opening,
            layers=LAYERS,
        )
        assert status == EXITS["done"] and "the vault was read" not in err, err
    assert (opened, ensured) == ([HOST, HOST], [host])


def _offered_at(monkeypatch: pytest.MonkeyPatch, folder: Path, held: object, route: str = "ssh") -> Any:
    """client/repair.py's offer at a client whose home is folder, the controller answering the layer its jobs read
    (client/settings.py's layer_of) with held as its fleet's rows and route as its host's template route (a host's own
    row), or held where an exit status, its line said: offer(run, **facts). The real answer: test_control_settings."""
    from claude_vm.control.client import repair
    from claude_vm.control.client import settings as client_settings

    def kept(controller: object, control_dir: object, command: object, connect: object, err: Any, host: str) -> object:
        if isinstance(held, int):
            print("error: the controller lab could not be reached", file=err)
            return held
        return {"fleet": held, "machines": {}, "hosts": {host: {"proxmox_template_route": route}}}

    monkeypatch.setattr(client_settings, "layer_of", kept)
    where = paths.Home(folder, folder / "state", folder / "key", "variable")
    controller: Any = SimpleNamespace(controller="lab")

    def offer(run: object, **facts: str) -> int | str:
        return repair.offer(where, controller, folder / "control", run, {}, {**REPAIR_FACTS, **facts})

    return offer


def test_the_offer_runs_the_repair_s_deploy_at_a_terminal_and_says_its_line_where_it_cannot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """client/repair.py's offer: at a terminal, on the SSH route the controller's layer gives, it says its offer and
    runs deploy --only template on the host (repaired): made once that opened the host and ended done, left where the
    login was left, the exit status where it failed once the login was asked or at a Ctrl-C (review 719's L1), left
    with UNMADE where it failed before; with no terminal, a detached run, the seed route (SEEDED, never aw init) or the
    layer unread (UNREAD), the line said, nothing run, left; a host out of form passed over."""
    from claude_vm.control.client import remote, repair
    from claude_vm.runs import ask

    ran: list[tuple[dict[str, object], object]] = []
    now: dict[str, Any] = {"exit": EXITS["done"], "seen": [repair.ASKED, repair.OPENED], "terminal": 0}

    def deployed(run: object, opening: Any, layers: object, **values: object) -> int:
        _, seen = opening.args
        seen.extend(now["seen"])
        ran.append((values, layers))
        return now["exit"]

    monkeypatch.setattr(deploy, "repaired", deployed)
    monkeypatch.setattr(ask, "terminal", lambda: now["terminal"])
    attended, detached = SimpleNamespace(set=(), detach=False), SimpleNamespace(set=(), detach=True)
    offer = _offered_at(monkeypatch, tmp_path, {})
    said = printer.said(repair.OFFER, {"text": REPAIR_WHY, "host": HOST})
    for change, answer, tail in (
        ({}, remote.OFFER_MADE, ""),
        ({"seen": [repair.ASKED]}, remote.OFFER_LEFT, ""),
        ({"seen": [repair.ASKED], "exit": EXITS["failed"]}, EXITS["failed"], ""),
        ({"seen": [], "exit": EXITS["refused"]}, remote.OFFER_LEFT, printer.said(repair.UNMADE, {"host": HOST}) + "\n"),
        ({"seen": [], "exit": EXITS["cancelled"]}, EXITS["cancelled"], ""),
    ):
        now.update({"exit": EXITS["done"], "seen": [repair.ASKED, repair.OPENED], **change})
        assert offer(attended) == answer and capsys.readouterr().err == f"{said}\n{tail}", change
    assert [values for values, _ in ran] == [{"host": HOST}] * 5 and all(layers for _, layers in ran)
    unoffered = printer.said(repair.UNOFFERED, {"text": REPAIR_WHY, "command": REPAIR_FACTS["command"]})
    seeded = printer.said(repair.SEEDED, {"text": REPAIR_WHY})
    for terminal, run, route, line in (
        (None, attended, "ssh", unoffered),
        (0, detached, "ssh", unoffered),
        (0, attended, "api", seeded),
    ):
        now["terminal"] = terminal
        offer = _offered_at(monkeypatch, tmp_path, {}, route)
        assert offer(run) == remote.OFFER_LEFT and capsys.readouterr().err == f"{line}\n", line
    why = "the controller lab could not be reached"
    unread = printer.said(repair.UNREAD, {"text": REPAIR_WHY, "why": why})
    now["terminal"] = 0
    assert _offered_at(monkeypatch, tmp_path, EXITS["failed"])(attended) == remote.OFFER_LEFT
    assert capsys.readouterr().err == f"{unread}\n"
    seed = _offered_at(monkeypatch, tmp_path, {}, "api")
    assert seed(attended, command="aw init") == remote.OFFER_LEFT and capsys.readouterr().err == f"{seeded}\n"
    assert offer(attended, host="-") == remote.OFFER_LEFT and capsys.readouterr().err == "" and len(ran) == 5


def test_the_repair_builds_by_the_settings_the_controller_keeps_never_this_computer_s_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review 715's H1: the layer the controller's jobs read (its cores, proxmox_template_rebuild false; its host's
    route) is the one the repair's run reads and its host is opened with (ensure judges host.values), this computer's
    settings.yml, which still says the old ones, never; this computer's client.yml read beside it. The service's own
    answer over an imported settings.yml: test_control_settings (review 719's H1)."""
    from claude_vm.engine import fleet as engine_fleet
    from claude_vm.engine import init_api
    from claude_vm.fleet import opened as fleet_opened
    from claude_vm.runs import ask

    (tmp_path / "fleet").mkdir()
    (tmp_path / "fleet" / "settings.yml").write_text("proxmox_template_cores: 4\nproxmox_template_rebuild: true\n")
    (tmp_path / "client.yml").write_text("run_lock: fleet\n")
    held = {"proxmox_template_cores": 8, "proxmox_template_rebuild": False}
    offer = _offered_at(monkeypatch, tmp_path, held)
    opened: dict[str, Any] = {}
    host = SimpleNamespace(fleet=SimpleNamespace(controller="c0"), close=lambda: None)

    def connect(home: object, reached: object, values: Mapping[str, Any], **more: object) -> object:
        opened.update({name: values[name].value for name in (*held, "run_lock", "proxmox_template_route")})
        return host

    async def signed_in(*given: object) -> object:
        return init_api.Login(SimpleNamespace(close=lambda: None), "root@pam", None)

    def deployed(run: object, opening: Any, layers: overrides.Layers, **values: object) -> int:
        settings = overrides.resolve(run.home, HOST, {}, environ={}, layers=layers)  # type: ignore[attr-defined]
        opened["run"] = {name: settings[name].value for name in held}
        reached = SimpleNamespace(host=SimpleNamespace(name=HOST), fields=SimpleNamespace(address="pve"), anchor=None)
        assert asyncio.run(opening(None, run.home, reached, (), {})) is host  # type: ignore[attr-defined]
        return EXITS["done"]

    for module, name, value in (
        (deploy, "repaired", deployed),
        (ask, "terminal", lambda: 0),
        (init_api, "signed_in", signed_in),
        (fleet_opened, "reaching", lambda *given, **more: ("https://pve:8006", None, None)),
        (fleet_opened, "connect", connect),
        (engine_fleet, "marked", lambda *given: None),
    ):
        monkeypatch.setattr(module, name, value)
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    assert offer(SimpleNamespace(set=(), detach=False, home=home)) == remote.OFFER_MADE
    assert opened == {"run": held, **held, "run_lock": "fleet", "proxmox_template_route": "ssh"}, opened


def test_the_repair_s_host_is_opened_with_the_administrator_s_login_once_its_pool_s_mark_names_this_controller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """client/repair.py's opened: the host's values read from the layers handed, the administrator's login asked at the
    run's terminal for the host's API, the host opened with it as its client and no vault read, then its pool's mark
    judged as at the controller its record names (fleet.marked, review 715's L5) before ensure reads the template: the
    host; fleet.Refused, the host closed, where the mark refuses; Proxmox's refusal of the login; None where the login
    was left, nothing opened. seen says the login was asked, and the host opened."""
    from claude_vm.control.client import repair
    from claude_vm.engine import fleet as engine_fleet
    from claude_vm.engine import init as engine_init
    from claude_vm.engine import init_api
    from claude_vm.fleet import opened as fleet_opened

    admin = SimpleNamespace(close=lambda: None)
    closed: list[str] = []
    host = SimpleNamespace(close=lambda: closed.append("host"), fleet=SimpleNamespace(controller="c0"))
    given: dict[str, object] = {}
    now: dict[str, object] = {}

    async def signed_in(asking: object, url: str, *more: object) -> object:
        given["url"] = url
        if isinstance(now["login"], Exception):
            raise now["login"]
        return now["login"]

    def connect(home: object, reached: object, values: object, **more: object) -> object:
        given.update(more)
        return host

    def marked(on: object, controller: str) -> None:
        given["marked"] = (on, controller)
        if now["mark"]:
            raise engine_fleet.Refused(str(now["mark"]))

    def resolve(*args: object, layers: object = None, **more: object) -> dict[str, object]:
        given["layers"] = layers
        return {}

    monkeypatch.setattr(overrides, "run_values", lambda *given, **more: {})
    monkeypatch.setattr(overrides, "resolve", resolve)
    monkeypatch.setattr(fleet_opened, "reaching", lambda *given, **more: ("https://pve.example:8006", None, None))
    monkeypatch.setattr(fleet_opened, "connect", connect)
    monkeypatch.setattr(init_api, "signed_in", signed_in)
    monkeypatch.setattr(engine_fleet, "marked", marked)
    fields = SimpleNamespace(address="pve.example")
    reached: Any = SimpleNamespace(host=SimpleNamespace(name=HOST), fields=fields, anchor=None)

    def opened(login: object, mark: str = "") -> tuple[object, list[str]]:
        now.update(login=login, mark=mark)
        given.clear()
        seen: list[str] = []
        try:
            layers: Any = LAYERS
            return asyncio.run(repair.opened(layers, seen, cast(Any, None), cast(Any, None), reached, (), {})), seen
        finally:
            now["seen"] = seen

    login = init_api.Login(admin, "root@pam", None)
    url = "https://pve.example:8006"
    assert opened(login) == (host, [repair.ASKED, repair.OPENED])
    assert given["client"] is admin and given["url"] == url and not given.get("vault"), given
    assert given["layers"] == LAYERS and given["marked"] == (host, "c0"), given
    with pytest.raises(fleet.Refused, match="^the pool is marked for another controller$"):
        opened(login, "the pool is marked for another controller")
    assert closed == ["host"] and now["seen"] == [repair.ASKED]
    with pytest.raises(fleet.Refused, match="^Proxmox refused the login$"):
        opened(engine_init.Refused("error: Proxmox refused the login"))
    assert opened(None) == (None, [repair.ASKED]) and "vault" not in given and "marked" not in given


@pytest.fixture(autouse=True)
def _no_threads_left() -> object:
    before, had = threading.active_count(), set(threading.enumerate())
    yield
    # A store's thread ends just after its close (shutdown(wait=False)), maybe after the test on a loaded host: joined
    # here for at most a second, where a thread left running still fails.
    for thread in set(threading.enumerate()) - had:
        thread.join(1)
    assert threading.active_count() <= before, [thread.name for thread in threading.enumerate()]
