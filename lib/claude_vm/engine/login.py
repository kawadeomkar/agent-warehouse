"""`login`, the sign-in queue (card G12; §16.4): each machine reached, then signed in to
each provider asked, in deploy's order, one machine after another, the work after the sign-ins run for every machine
once the last prompt is answered; with no name, how every machine is signed in, read at once. A provider is
`Provider`'s shape (engine/signin_claude.py, signin_github.py, signin_tailscale.py). A failure is said in its turn and
raised at the end, but inside deploy (`queue(..., in_deploy=True)`), which raises only the work after a sign-in."""

from __future__ import annotations

import dataclasses
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from ..fleet import hosts, overrides, paths, sealed
from ..guest import remote
from ..guest.layer2 import step
from ..hosts import model
from ..pve.answers import ProxmoxError
from ..runs.stages import DEPLOY, Declared, Stage
from ..schema import printer
from ..schema.printer import said
from ..schema.words import EXITS, Line
from ..ssh import runner
from ..text import one_line
from ..vendors.transport import TransportError
from . import adoption, claims, fleet, report, routes, runlocks
from .configure import SUDO, beneath, flag_of, in_vain, listed_settings, settings_of

if TYPE_CHECKING:
    from ..runs.attached import Context

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
ORDER = ("claude", "github", "tailscale")
STAGE = "sign-in"
FINISH = "finish"
DECLARED = Declared(
    "login", (next(stage for stage in DEPLOY.stages if stage.key == STAGE), Stage(FINISH, "finish", quiet=True))
)
QUICK = runner.Limits(seconds=30.0, silent=None)
SIGNED_IN, SKIPPED, FAILED, NOT_WANTED, STOPPED = "signed in", "skipped", "failed", "not wanted", "stopped"
ENDS = (SIGNED_IN, SKIPPED, FAILED, NOT_WANTED, STOPPED)
UNREACHED = "{name} could not be reached, so it was not signed in: {why} {line} signs it in later."
NOT_LET_IN = "{name} was not signed in: {why} {line} signs it in later."
AUTO_NOT_LET_IN = (
    "{name} was not signed in: {user}, the account machines.yml opts it into, answered and let in no key this"
    " computer's ssh offered it, though {person} did: {deploy} makes {user} with the keys vm_ssh_public_keys lists,"
    " then {line} signs it in."
)
STOPPED_VM = "{name} is stopped, so it was not signed in: {line} starts it and configures it, then {login} signs it in."
RUNS_UNREAD = "{name} was not signed in: {why}; {login} tries it again."
UNNAMED = "{name} was not reached, since a machine is reached by its name."
NOT_READ = "The sign-ins of {name} were not read: {why}."
NO_ADDRESS = (
    "{name} is running and reported no address, so there is nothing to connect to: {status} shows the fleet; wait for"
    " its guest agent, then {login} signs it in."
)
BROKE = "{name}: the {provider} sign-in failed: {why} {line} signs it in later."
UNREAD = "{name}: aw could not read how it is signed in to {provider}: {why} {line} reads it again."
AFTER_BROKE = "{name}: the work after the {provider} sign-in failed: {why} {line} does it again."
NOT_BEGUN = "not begun: the run is stopping"
STOPPED_AT = "stopped at its sign-in: the run is stopping"
NOBODY = "nobody to ask: run it at a terminal"


@dataclasses.dataclass(frozen=True)
class State:
    """What a provider read of one machine's sign-in: whether a sign-in is wanted there, the sentence that says how it
    is signed in, and NEXT STEPS's line ("" where nothing is left)."""

    wanted: bool
    said: str
    left: str = ""


@dataclasses.dataclass(frozen=True)
class Ended:
    """How a provider's sign-in of one machine ended: one of ENDS, and why where it failed. The provider said it."""

    end: str
    why: str = ""


class Failing(Exception):
    """A provider's state of a machine read, which fails the machine with its own sentence, said by the provider as
    attend says an Ended's: the queue neither wraps it in BROKE nor says the state unread."""

    def __init__(self, sentence: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence


@dataclasses.dataclass
class Facts:
    """One machine's facts in one run, by provider's name: the state each read there, and how each sign-in ended."""

    states: dict[str, State] = dataclasses.field(default_factory=dict)
    ended: dict[str, str] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(eq=False)
class Target:
    """One machine of the queue: its name, its key (identity), the step Context its providers reach it through, the
    run (runs/attached.py's Context, which asks), the host's flag of its lines, the fleet's Target of it (vm, which
    holds its record), and the agents' word that someone is at the screen (attended)."""

    name: str
    key: str
    ctx: step.Context
    run: Context
    host_flag: str
    vm: fleet.Target
    attended: bool = False


class Provider(Protocol):
    """A sign-in of the queue (§16.4): name, --only's value and its NEXT STEPS matter; state reads one machine,
    nothing changed on it (Failing where it fails the machine, said); wanted decides from that machine's facts alone;
    attend signs it in, saying each end itself; after runs the work a sign-in leads to on every machine signed in, at
    once, giving each failure's sentence by key, said."""

    name: str

    async def state(self, target: Target) -> State: ...

    def wanted(self, target: Target, facts: Facts) -> bool: ...

    async def attend(self, target: Target) -> Ended: ...

    async def after(self, targets: Sequence[Target]) -> dict[str, str]: ...


def declared(only: str | None) -> Declared:
    """What a run declares, as the live view draws it: --only's one sign-in, or every one, so that no provider it never
    asks is drawn to come (card C60)."""
    if only is None:
        return DECLARED
    signing, finish = DECLARED.stages
    asked = dataclasses.replace(signing, steps=tuple(each for each in signing.steps if each.key == only))
    return Declared(DECLARED.title, (asked, finish))


def providers(only: str | None, *, host: fleet.Host | None, route: routes.Route | None) -> tuple[Provider, ...]:
    """The providers a run signs in to, in deploy's order: --only's one, or every one built, each given the run's host
    and route (None in a test that reaches no fleet)."""
    from ..runs import detached
    from . import signin_claude, signin_github, signin_tailscale

    built: dict[str, Provider] = {
        signin_claude.NAME: signin_claude.Claude(host, route),
        signin_github.NAME: signin_github.GitHub(host, route, detached.handed()),
        signin_tailscale.NAME: signin_tailscale.Tailscale(host, route),
    }
    return tuple(built[name] for name in ORDER if name in built and only in (None, name))


@dataclasses.dataclass(eq=False)
class Queue:
    """One run's queue: the run, its route, the providers asked, whether a sign-in may prompt (names given, or deploy)
    and a person can answer one, inside deploy, and for an agent's run; each machine's facts and its failures, by
    key."""

    run: Context
    route: routes.Route
    asked: tuple[Provider, ...]
    prompts: bool
    answers: bool
    in_deploy: bool = False
    agent: bool = False
    facts: dict[str, Facts] = dataclasses.field(default_factory=dict)
    failed: dict[str, list[str]] = dataclasses.field(default_factory=dict)
    late: dict[str, list[str]] = dataclasses.field(default_factory=dict)

    def _failed(self, target: Target, sentence: str, *, after: bool = False) -> None:
        (self.late if after else self.failed).setdefault(target.key, []).append(one_line(sentence, None))

    async def _read(self, target: Target, provider: Provider) -> State | str:
        """provider's state of target read and said, kept in its facts; where it broke, or failed the machine
        (Failing), said and failed, its step's why."""
        key = target.key
        try:
            state = await provider.state(target)
        except Failing as failing:
            self._failed(target, failing.sentence)
            self.facts.setdefault(key, Facts()).ended[provider.name] = FAILED
            return failing.sentence
        except Exception as error:
            if self.prompts:
                self._broke(target, provider, error)
            else:
                self._unread(target, provider, error)
            return "its state could not be read"
        self.facts.setdefault(key, Facts()).states[provider.name] = state
        report.say(self.run, key, provider.name, state.said, state.left)
        return state

    def _broke(self, target: Target, provider: Provider, error: Exception) -> None:
        line = Line("login", {"names": [target.name], "only": provider.name}, host_flag=target.host_flag)
        why = one_line(str(error), None) or type(error).__name__
        sentence = said(BROKE, {"name": target.name, "provider": provider.name, "why": full_stop(why), "line": line})
        report.say(self.run, target.key, provider.name, sentence, _line(line))
        self._failed(target, sentence)
        self.facts.setdefault(target.key, Facts()).ended[provider.name] = FAILED

    def _unread(self, target: Target, provider: Provider, error: Exception) -> None:
        line = Line("login", {"only": provider.name}, host_flag=target.host_flag)
        why = one_line(str(error), None) or type(error).__name__
        sentence = said(UNREAD, {"name": target.name, "provider": provider.name, "why": full_stop(why), "line": line})
        report.say(self.run, target.key, provider.name, sentence, _line(line))
        self._failed(target, sentence)

    def _step(self, target: Target, provider: Provider, outcome: str | None = None, why: str = "") -> None:
        extra: dict[str, object] = {"stage": STAGE}
        if outcome is not None:
            extra["outcome"] = outcome
        if why:
            extra["why"] = why
        self.run.emit("step", target.key, provider.name, **extra)

    async def _turn(self, target: Target, provider: Provider) -> None:
        """target's sign-in to provider: its state read and said, then, wanted and answerable, attended; a stop at its
        prompt (a person's Ctrl-C) ends it stopped."""
        import asyncio

        self._step(target, provider)
        state = await self._read(target, provider)
        facts = self.facts.setdefault(target.key, Facts())
        if isinstance(state, str):
            self._step(target, provider, "failed", state)
            return
        if not (self.prompts and provider.wanted(target, facts)):
            facts.ended[provider.name] = NOT_WANTED
            self._step(target, provider, "done")
            return
        if not self.answers:
            facts.ended[provider.name] = SKIPPED
            self._step(target, provider, "skipped", NOBODY)
            return
        try:
            ended = await provider.attend(target)
        except asyncio.CancelledError:
            if not self.run.cancelled.is_set():
                raise
            facts.ended[provider.name] = STOPPED
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                raise
            ended = Ended(STOPPED)
        except Exception as error:
            self._broke(target, provider, error)
            self._step(target, provider, "failed", "the sign-in broke")
            return
        facts.ended[provider.name] = ended.end
        if ended.end == FAILED:
            self._failed(target, ended.why)
            self._step(target, provider, "failed", ended.why)
        elif ended.end == SIGNED_IN:
            self._step(target, provider, "done")
        else:
            self._step(target, provider, "skipped", ended.end)

    async def sign_in(self, targets: Sequence[Target]) -> None:
        """Each of targets in turn, each provider asked in its order, one attend at a time; then each provider's work
        after its sign-ins, for every machine it signed in, at once. A run that stops ends the turns and does no work
        after them."""
        for target in targets:
            if self.run.cancelled.is_set():
                return
            await self.route.ready()
            for provider in self.asked:
                if self.run.cancelled.is_set():
                    return
                await self._turn(target, provider)
        if self.run.cancelled.is_set():
            return
        await self.route.ready()
        for provider in self.asked:
            done = [each for each in targets if self._ended(each, provider) == SIGNED_IN]
            if not done:
                continue
            try:
                failed = await provider.after(done)
            except Exception as error:
                why = full_stop(one_line(str(error), None) or type(error).__name__)
                failed = {}
                for each in done:
                    line = Line("deploy", {"names": [each.name], "only": "configure"}, host_flag=each.host_flag)
                    fields = {"name": each.name, "provider": provider.name, "why": why, "line": line}
                    failed[each.key] = said(AFTER_BROKE, fields)
                    report.say(self.run, each.key, provider.name, failed[each.key], _line(line))
            for key, sentence in failed.items():
                if sentence:
                    self.late.setdefault(key, []).append(one_line(sentence, None))

    async def reached(self, host: fleet.Host, found: Sequence[fleet.Target], only: str | None, attended: bool) -> None:
        """found reached (reach), each not reached failed, then those reached signed in (sign_in): the facts and the
        failures kept on the queue as they come, read at a stop as at the end (§16.4)."""
        matter = self.asked[0].name if self.asked else ORDER[0]
        reached, unreached = await reach(self.run, host, self.route, found, only, matter)
        for key, sentence in unreached.items():
            self.failed.setdefault(key, []).append(one_line(sentence, None))
        await self.sign_in(targets(self.run, host, reached, attended, self.agent))

    async def report(self, targets: Sequence[Target]) -> None:
        """How every one of targets is signed in to each provider asked, read at once: nothing asked or started."""
        import asyncio

        async def one(target: Target) -> None:
            for provider in self.asked:
                self._step(target, provider)
                state = await self._read(target, provider)
                self._step(target, provider, "done" if isinstance(state, State) else "failed")

        async with asyncio.TaskGroup() as group:
            for target in targets:
                group.create_task(one(target))

    def _ended(self, target: Target, provider: Provider) -> str:
        return self.facts.get(target.key, Facts()).ended.get(provider.name, "")

    def raised(self) -> dict[str, list[str]]:
        """Each machine's failures to raise at the end, by key: the work after a sign-in's always, the sign-ins' own
        and a machine not reached but inside deploy."""
        keys = dict.fromkeys([*self.failed, *self.late])
        return {
            key: [*([] if self.in_deploy else self.failed.get(key, [])), *self.late.get(key, [])]
            for key in keys
            if self.late.get(key) or not self.in_deploy
        }


def full_stop(text: str) -> str:
    """text ending its sentence."""
    return text if text.endswith((".", "!", "?")) else text + "."


def _line(line: Line) -> str:
    return printer.line(line.verb, dict(line.values), refused=False, host_flag=line.host_flag)


def _again(name: str, only: str | None, host_flag: str) -> Line:
    return Line("login", {"names": [name], **({"only": only} if only else {})}, host_flag=host_flag)


async def reach(
    run: Context, host: fleet.Host, route: routes.Route, found: Sequence[fleet.Target], only: str | None, matter: str
) -> tuple[list[tuple[fleet.Target, runner.Target, runner.Target | None]], dict[str, str]]:
    """Each of found reached at once, `true` answered, one that opts in to aw-auto as it too (its acts as root then
    go as it, card L55): those reached, their runner Targets (aw-auto's last, else None), and the sentence of each that
    was not (stopped, its state unread, no address, refused by the route, or no answer), by key, said under matter
    with NEXT STEPS's line; one with no name said by its target.said and passed. routes.Unusable stops the run."""
    import asyncio

    failed: dict[str, str] = {}

    def unreached(target: fleet.Target, why: str) -> None:
        line = _again(target.name, only, flag_of(host, target))
        told = runner.ended_at_once(target.name, target.address, why)
        values = {"name": target.name, "why": full_stop(told or one_line(why, 300)), "line": line}
        sentence = said(NOT_LET_IN if told else UNREACHED, values)
        report.say(run, target.identity, matter, sentence, _line(line))
        failed[target.identity] = sentence

    await route.ready()
    running: list[fleet.Target] = []
    for target in found:
        if not target.name:
            report.say(run, target.identity, matter, UNNAMED.format(name=target.said), "")
            continue
        login = _again(target.name, only, flag_of(host, target))
        if target.runs_unread:
            values = {"name": target.name, "why": one_line(target.runs_unread, 300), "login": login}
            sentence = said(RUNS_UNREAD, values)
            report.say(run, target.identity, matter, sentence, _line(login))
            failed[target.identity] = sentence
        elif target.kind != fleet.MACHINE and not target.running:
            values = {"names": [target.name], "start": True}
            start = Line("deploy", values, host_flag=host.host_flag)
            sentence = said(STOPPED_VM, {"name": target.name, "line": start, "login": login})
            report.say(run, target.identity, matter, sentence, _line(start))
            failed[target.identity] = sentence
        elif not target.address:
            status = Line("status", {}, host_flag=host.host_flag)
            sentence = said(NO_ADDRESS, {"name": target.name, "status": status, "login": login})
            report.say(run, target.identity, matter, sentence, _line(login))
            failed[target.identity] = sentence
        else:
            running.append(target)
    made: list[tuple[fleet.Target, runner.Target, runner.Target | None]] = []
    for target in running:
        try:
            [reached] = await route.targets([target])
            root = None
            if target.automation:
                [root] = await route.targets([dataclasses.replace(target, user=target.automation)])
        except routes.Unusable:
            raise
        except routes.Refused as refused:
            unreached(target, refused.sentence)
            continue
        made.append((target, reached, root))

    async def one(target: fleet.Target, reached: runner.Target) -> str:
        master = await route.ensure(reached)
        if master is not None and not master.ok:
            return master.said or "its connection did not open"
        result = await runner.run(run.job, reached, ["true"], None, QUICK, dict(host.environ))
        if isinstance(result, runner.Done) and result.status == 0:
            return ""
        return getattr(result, "said", "") or "it did not answer"

    async def both(target: fleet.Target, reached: runner.Target, root: runner.Target | None) -> tuple[str, bool]:
        why = await one(target, reached)
        return (why, False) if why or root is None else (await one(target, root), True)

    def unauto(target: fleet.Target) -> None:
        flag = flag_of(host, target)
        line, deploy = _again(target.name, only, flag), Line("deploy", {"names": [target.name]}, host_flag=flag)
        values = {"name": target.name, "user": target.automation, "person": target.user, "deploy": deploy, "line": line}
        sentence = said(AUTO_NOT_LET_IN, values)
        report.say(run, target.identity, matter, sentence, _line(deploy))
        failed[target.identity] = sentence

    whys = await asyncio.gather(*(both(*each) for each in made))
    kept: list[tuple[fleet.Target, runner.Target, runner.Target | None]] = []
    for each, (why, auto) in zip(made, whys, strict=True):
        if auto and runner.key_refused(why):
            unauto(each[0])
        elif why:
            unreached(each[0], why)
        else:
            kept.append(each)
    return kept, failed


def targets(
    run: Context,
    host: fleet.Host,
    reached: Sequence[tuple[fleet.Target, runner.Target, runner.Target | None]],
    attended: bool,
    agent: bool = False,
) -> list[Target]:
    """Each reached machine as the queue's Target: its step Context, under its own settings (configure.settings_of: the
    host's for a VM, configure.listed_settings for a listed machine), no sign-in following, as its account, its sudo
    the machine's own, asking the run's password where it must; its acts as root as aw-auto where it opts in. An
    agent's run (agent) leaves out what it gives in vain (configure.in_vain), and GitHub's token where withheld."""
    made = []
    for target, runner_target, root in reached:
        under = beneath(host, in_vain(host, target, agent))
        own = listed_settings(under, target) if target.kind == fleet.MACHINE else None
        settings = {**settings_of(under, target, own, agent), "claude_code_sign_in_follows": False}
        password = remote.Password(lambda: host.password)
        ctx = step.Context(
            run.job, runner_target, target.identity, settings, dict(host.environ), run.cancelled, None, SUDO, password
        )
        ctx = dataclasses.replace(ctx, root=root) if root is not None else ctx
        made.append(Target(target.name, target.identity, ctx, run, flag_of(host, target), target, attended))
    return made


async def queue(
    run: Context,
    host: fleet.Host,
    route: routes.Route,
    found: Sequence[fleet.Target],
    only: str | None,
    *,
    answers: bool,
    attended: bool = False,
    in_deploy: bool = False,
    agent: bool = False,
) -> Queue:
    """found reached, then signed in, one machine after another (Queue.reached), to only's provider or every one built:
    the run's queue, and deploy's (in_deploy). The Queue: its raised(), each machine's failures to raise, by key, a
    machine not reached among them, and its facts. answers: a person can answer a prompt (a terminal, or attended)."""
    signing = Queue(run, route, providers(only, host=host, route=route), True, answers, in_deploy, agent)
    await signing.reached(host, found, only, attended)
    return signing


@dataclasses.dataclass(frozen=True)
class Asked:
    """What a login run asks: the names, the one sign-in (None: all), --take-over, the settings its --set gave by name,
    whether a person can answer a prompt and whether the agents' server says one is at the screen; of the names, those
    machines.yml lists, and whether an agent's tool asked."""

    names: tuple[str, ...]
    only: str | None
    take_over: bool
    given: tuple[str, ...]
    answers: bool
    attended: bool
    machines: tuple[str, ...] = ()
    agent: bool = False


@dataclasses.dataclass(frozen=True)
class Deciding:
    """What a login's start decided of the listed machines it names (§16.4): the decision the run's later read keeps
    (adoption.kept), each machine's decision, each one refused or not reached, by key: its name and its sentence; the
    run locks of those it signs in, held to the run's end (runlocks.Held); and how many its run lock refused (3)."""

    decided: adoption.Decided
    decisions: tuple[adoption.PartyDecision, ...]
    left: Mapping[str, tuple[str, str]]
    unreached: int
    held: runlocks.Held
    refused: int = 0


async def deciding(run: Context, host: fleet.Host, route: routes.Route, asked: Asked) -> Deciding | None:
    """Each listed machine asked read for its marker and decided (adoption.decide_party) before anything is read of its
    sign-ins: a login changes a machine, and adopts none, so only a marker of this fleet's lets one in, and an agent's
    tool is asked as such; one not reached, or refused, said and left out. Each let in takes its run lock first, waiting
    where a person answers (a terminal, or attended); one whose lock is not taken is left out too, refused. None where
    no listed machine is named."""
    import asyncio

    if not asked.machines:
        return None
    found = await asyncio.to_thread(fleet.requested, host, asked.machines, change=False, addresses=False)
    reached = await route.targets(found.targets)
    held = runlocks.Held(run, host)
    try:
        return await _decided(run, host, asked, list(zip(found.targets, reached, strict=True)), held)
    except BaseException:
        await held.ended()
        raise


async def _decided(
    run: Context,
    host: fleet.Host,
    asked: Asked,
    found: Sequence[tuple[fleet.Target, runner.Target]],
    held: runlocks.Held,
) -> Deciding:
    """deciding's walk of each machine in its run locks' one order (runlocks.ordered), each it lets in under its run
    lock (held)."""
    import asyncio

    from ..guest import marker

    way = adoption.Asked.AGENT if asked.agent else adoption.Asked.PLAIN
    party = adoption.party_of(host.fleet)
    reads: dict[str, marker.Absent | marker.Fields | marker.Unreadable] = {}
    decisions: list[adoption.PartyDecision] = []
    left: dict[str, tuple[str, str]] = {}
    unreached = refused = 0
    for target, at in await asyncio.to_thread(runlocks.ordered, found):
        read = await marker.read(run.job, at, env=dict(host.environ))
        if isinstance(read, marker.NotReached) and runner.key_changed(read.why) and at.known_hosts is not None:
            from . import deploy

            sentence = deploy.unreached(target.name, at, read.why, strict=True)
            rekey = printer.line("deploy", {"names": [target.name]}, refused=False, host_flag="")
            report.say(run, target.identity, "vm", sentence, rekey)
            left[target.identity], unreached = (target.name, sentence), unreached + 1
            continue
        if isinstance(read, marker.NotReached):
            again = _again(target.name, asked.only, "")
            values = {"name": target.name, "why": full_stop(one_line(read.why, 300)), "line": again}
            sentence = said(UNREACHED, values)
            report.say(run, target.identity, "vm", sentence, _line(again))
            left[target.identity], unreached = (target.name, sentence), unreached + 1
            continue
        decision = adoption.decide_party(party, read, way, machine=target.name)
        if decision.outcome is adoption.Outcome.REFUSE:
            deploy = printer.line("deploy", {"names": [target.name]}, refused=False, host_flag="")
            report.say(run, target.identity, "vm", decision.sentence, deploy)
            left[target.identity] = (target.name, decision.sentence)
        else:
            again = _again(target.name, asked.only, "")
            waits = asked.answers and not asked.agent
            busy = await held.take(target.identity, target.name, at, read, wait=waits, line=again)
            if busy is not None:
                report.say(run, target.identity, "vm", busy, "")
                left[target.identity], refused = (target.name, busy), refused + 1
                continue
        reads[target.name] = read
        decisions.append(decision)
    how = dict.fromkeys(reads, way)
    return Deciding(adoption.Decided(host.fleet, reads, how), tuple(decisions), left, unreached, held, refused)


def _refused(sentence: str) -> int:
    print(f"error: {one_line(sentence, None).removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


async def _stood_back(run: Context, host: fleet.Host, asked: Asked, found: Sequence[fleet.Target]) -> dict[str, str]:
    """Another computer's line on each of found met by machine_claims' rule (claims.stand_back), as code and destroy
    meet one: said, or the machine refused, nothing sent, with the line that takes it over; those refused, by key."""
    import asyncio

    mine = await asyncio.to_thread(claims.this, run.job)
    rule = str(host.values["machine_claims"].value)
    refused: dict[str, str] = {}
    for target in found:
        values = {"only": asked.only} if asked.only else {}
        line = claims.again("login", values, host.host_flag, names=[target.name])
        try:
            met = claims.stand_back(target.name, target.record, mine, rule, asked.take_over, line)
        except claims.Claimed as claimed:
            sentence = claims.said(target.name, claimed.met, rule, False, line, writes=False, settings=asked.given)
            report.say(run, target.identity, "vm", sentence, "")
            refused[target.identity] = sentence
            continue
        if met:
            report.say(run, target.identity, "vm", met, "")
    return refused


def _ends(
    run: Context,
    found: Sequence[fleet.Target],
    failed: Mapping[str, Sequence[str]],
    stopped: bool,
    turned: Mapping[str, Facts] | None = None,
) -> int:
    """Each machine's end, in found's order: failed with its failures; where the run stopped, what its turn did (turned,
    the queue's facts): succeeded once it ended, cancelled where it stopped at a prompt or never began; else
    succeeded. The run's exit status."""
    status = EXITS["done"]
    for target in found:
        key = target.identity
        ended = (turned or {}).get(key, Facts()).ended
        run.emit("stage", key, FINISH)
        if failed.get(key):
            run.emit("end", key, " ".join(failed[key]), outcome="failed")
            status = EXITS["failed"] if status == EXITS["done"] else status
        elif stopped and STOPPED in ended.values():
            run.emit("end", key, STOPPED_AT, outcome="cancelled")
        elif stopped and not ended:
            run.emit("end", key, NOT_BEGUN, outcome="cancelled")
        else:
            run.emit("end", key, "", outcome="succeeded")
    return EXITS["cancelled"] if stopped else status


async def signed_in(run: Context, host: fleet.Host, asked: Asked) -> int:
    """The login run on host: with names, each listed machine decided first (deciding), then each named stood back from
    or queued (queue); with none, the report of every machine the fleet owns (Queue.report). The exit status, the
    listed machines' decisions' (adoption.run_exit) where the queue's is done."""
    import asyncio

    requested = await asyncio.to_thread(fleet.requested, host, asked.names, change=bool(asked.names))
    vms = not asked.names or len(asked.machines) < len(asked.names)
    route = await routes.settle(run, host, vms=vms)
    started = await deciding(run, host, route, asked)
    try:
        status = await _signing(run, host, route, asked, requested, started)
    finally:
        if started is not None:
            await started.held.ended()
    return EXITS["failed"] if started is not None and started.held.lost else status


async def _signing(
    run: Context,
    host: fleet.Host,
    route: routes.Route,
    asked: Asked,
    requested: fleet.Requested,
    started: Deciding | None,
) -> int:
    """signed_in's work once its start decided (started), each machine let in under its run lock."""
    found = list(adoption.kept(None if started is None else started.decided, requested.targets))
    for line in requested.said:
        report.say(run, None, "fleet", line, "")
    for target in found:
        run.emit("stage", target.identity, STAGE, name=target.name)
    left: Mapping[str, tuple[str, str]] = {} if started is None else started.left
    for key, (name, sentence) in left.items():
        run.emit("stage", key, STAGE, name=name)
        run.emit("stage", key, FINISH)
        run.emit("end", key, sentence, outcome="failed")
    status = await _queued(run, host, route, asked, found)
    if started is None or status != EXITS["done"]:
        return status
    status = adoption.run_exit(started.decisions, failed=started.unreached)
    held_back = started.refused and status in (EXITS["done"], EXITS["left_out"])
    return EXITS["machine_refused"] if held_back else status


async def _queued(
    run: Context, host: fleet.Host, route: routes.Route, asked: Asked, found: Sequence[fleet.Target]
) -> int:
    """found stood back from and queued, or the bare report: the exit status of their ends (_ends)."""
    import asyncio

    failed: dict[str, list[str]] = {}
    signing = Queue(run, route, providers(asked.only, host=host, route=route), True, asked.answers, agent=asked.agent)
    try:
        if asked.names:
            refused = await _stood_back(run, host, asked, found)
            failed.update({key: [sentence] for key, sentence in refused.items()})
            going = [target for target in found if target.identity not in refused]
            await signing.reached(host, going, asked.only, asked.attended)
            raised = signing.raised()
        else:
            raised = await _report(run, host, route, found, asked.only)
    except asyncio.CancelledError:
        if not run.cancelled.is_set():
            raise
        _ends(run, found, _joined(failed, signing.raised()), True, signing.facts)
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise
        return EXITS["cancelled"]
    return _ends(run, found, _joined(failed, raised), run.cancelled.is_set(), signing.facts)


def _joined(*failures: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    joined: dict[str, list[str]] = {}
    for each in failures:
        for key, sentences in each.items():
            joined.setdefault(key, []).extend(sentences)
    return joined


async def _report(
    run: Context, host: fleet.Host, route: routes.Route, found: Sequence[fleet.Target], only: str | None
) -> dict[str, list[str]]:
    """The bare login's report: every running machine reached and read at once, a stopped one, one whose state was not
    read and one with no name said and passed; one not reached, or whose read broke, failed."""
    asked = providers(only, host=host, route=route)
    signing = Queue(run, route, asked, False, False)
    matter = asked[0].name if asked else ORDER[0]
    running = [target for target in found if target.running]
    for target in found:
        name = target.name or target.said
        if target.runs_unread:
            report.say(run, target.identity, matter, NOT_READ.format(name=name, why=target.runs_unread), "")
        elif not target.running:
            report.say(run, target.identity, matter, f"{name} is stopped, so its sign-ins were not read.", "")
    reached, unreached = await reach(run, host, route, running, only, matter)
    await signing.report(targets(run, host, reached, False))
    failed = {key: [one_line(sentence, None)] for key, sentence in unreached.items()}
    for key, sentences in signing.raised().items():
        failed.setdefault(key, []).extend(sentences)
    return failed


def run(given: Any, **values: object) -> int:
    """login's handler (words.py's row): the run, under each named machine's lock, or none for the report, against no
    Proxmox host where every name is a listed machine (fleet.open_machines, card J14). The exit status: 0 where every
    machine was signed in or read, 1 for a refusal before the run, 2 where one failed, 130 for a run cancelled."""
    only = str(values.get("only") or "") or None
    environ = dict(os.environ)
    asked_names = values.get("names") or ()
    assert isinstance(asked_names, (list, tuple))
    names = tuple(str(name) for name in asked_names)
    words = tuple(str(word) for word in getattr(given, "set", ()) or ())
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        layout = hosts.Layout(home, environ)
        machine = fleet.listed_refusal("login", values, fleet.listed(home, names) if names else ())
        if machine is not None:
            return _refused(machine)
        listed = fleet.listed_names(home, names) if names else ()
        alone = fleet.every_listed(home, names)
        reached = None if alone else hosts.reach(layout, model.Request(host=str(values.get("host") or ""), names=names))
        many = reached is not None and layout.many()
        for note in reached.notes if reached is not None else ():
            print(f"warning: {note.text}" if note.level == "warning" else note.text, file=sys.stderr)
        host_name = fleet.LISTED if reached is None else reached.host.name
        given_values = overrides.run_values(words, secrets=(), environ=environ)
        settings = overrides.resolve(home, host_name, given_values, environ=environ)
    except (hosts.Refused, overrides.Refused, paths.Refused, fleet.Refused, ValueError) as error:
        return _refused(str(error))

    from .. import runs
    from ..runs import ask, detached, live, locks, textlog

    spelled = {name.lower(): name for name in listed}
    away = getattr(given, "detached_run", False) is True
    starter = detached.starter() if away else {"kind": "terminal"}
    attended = getattr(given, "attended", False) is True
    asked = Asked(
        names,
        only,
        values.get("take_over") is True,
        claims.given({"set": list(words)}),
        ask.terminal() is not None or attended,
        attended,
        listed,
        starter["kind"] == "mcp",
    )
    verbosity = getattr(given, "verbosity", 0)
    flag = None if values.get("host") else host_name if many else ""
    title = printer.line("login", values, refused=True, host_flag=flag)

    async def body(ctx: Context) -> int:
        import asyncio

        view = live.Live(
            ctx.job,
            declared(only),
            verbosity=verbosity if isinstance(verbosity, int) else 0,
            cancelled=ctx.cancelled,
            title=title,
            host=host_name if many else "",
        )
        try:
            if reached is None:
                host = await asyncio.to_thread(fleet.open_machines, home, words, environ, aside=view.aside)
            else:
                host = await asyncio.to_thread(fleet.open_for_run, home, reached, words, environ, aside=view.aside)
        except (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused) as error:
            return _refused(fleet.sentence(error))
        with host:
            try:
                return await signed_in(ctx, host, asked)
            except (fleet.Refused, routes.Refused) as error:
                return _refused(getattr(error, "sentence", None) or str(error))
            except (ProxmoxError, TransportError) as error:
                return _refused(f"{host.name} could not be read: {fleet.sentence(error)}")

    draft = runs.Draft(
        paths.jobs_dir(home),
        "login",
        title,
        host_name,
        [],
        starter,
        True,
        inputs={"names": list(names)},
        values=values,
        lock_machines=[
            (fleet.LISTED, spelled[name.lower()]) if name.lower() in spelled else (host_name, name) for name in names
        ],
        lock_policy=locks.policy_of(str(settings["run_lock"].value)),
        logs=textlog.logs(home, given),
        detached_limit=detached.limit_of(settings["run_detached_limit"].value),
        ready=fleet.key_ready(home, settings, environ),
    )
    return runs.run(draft, body)
