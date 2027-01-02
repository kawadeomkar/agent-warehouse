"""The kind names.RENEW_GITHUB: the owner's GitHub login, gh's hosts.yml kept in the key holder's store, refreshed by
the real gh in the job's private folder and put back only where gh exits 0, its token and expiry kept beside it and
offered to each running machine by layer 2's github-auth step in the same job, and at each run after to one it missed,
to none while the fleet's GitHub App opt-in is on; and the first sign-in, gh's device flow on the controller, its code
and page events of an observed sign-in (§16.11)."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import signal
import stat
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Protocol, TypeIs

from claude_vm.control import names
from claude_vm.control.keys import store
from claude_vm.control.service import jobs
from claude_vm.control.service.api import Refused as Answered
from claude_vm.secret import Secret
from claude_vm.text import one_line, plain_text

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.job.main import Context
    from claude_vm.control.service.attention import Item
    from claude_vm.guest.layer2.github import Found, State
    from claude_vm.guest.layer2.step import AnyStep, Difference, Ran
    from claude_vm.guest.layer2.step import Context as Machine
    from claude_vm.runs.job import Job as Run

GH: Final = "/usr/bin/gh"
HOST: Final = "github.com"
CONTROLLER: Final = "controller"
LEEWAY: Final = 600
PERIOD: Final = LEEWAY // 2
ROW: Final = "github"
LOCK: Final = f"login:{HOST}"
WAIT: Final = 20.0
FLOW: Final = 930.0
LOGIN_MOST: Final = 16384
PATH: Final = "/usr/local/bin:/usr/bin:/bin"
CONFIG: Final = ".config/gh"
STATE: Final = ".local/state"
FOLDERS: Final = (".config", CONFIG, ".local", STATE, f"{STATE}/gh")
OWN: Final = (CONFIG, f"{STATE}/gh")
PARENTS: Final = (STATE, ".local", ".config")
HOSTS: Final = "hosts.yml"
MODE: Final = 0o600
FOLDER_MODE: Final = 0o700
TOKEN: Final = ("auth", "token", "--hostname", HOST)
SIGN_IN: Final = (
    "auth", "login", "--hostname", HOST, "--git-protocol", "https", "--web", "--skip-ssh-key", "--expiring",
    "--insecure-storage",
)  # fmt: skip
BROKERED: Final = ("read:public_key",)
SCOPE: Final = re.compile(r"[a-z][a-z_:]{0,63}")
CHECK: Final = "check"
ASKED: Final = ("signin", "deliver", "names", CHECK)
WORD: Final = re.compile(r"[!-~]{1,255}")
RENEWED: Final = "github.renewed"
EXPIRY: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z")


def handed(inputs: Mapping[str, object]) -> tuple[str, ...]:
    """The VMs' identities of the running machines the service handed the renewal in its inputs (FACTS), each once:
    those its grant is opened with, so it reads their host keys alone (service.Allowed.handed); none out of form."""
    from claude_vm import checks

    said = inputs.get(FACTS)
    running = said.get("running") if isinstance(said, dict) else None
    each = [one.get("identity") if isinstance(one, dict) else None for one in running or ()]
    return tuple(dict.fromkeys(one for one in each if isinstance(one, str) and checks.HOST_KEY_ALIAS_RE.fullmatch(one)))


PLAN: Final = jobs.Plan(
    lambda arguments: {LOCK: jobs.Mode.EXCLUSIVE},
    lambda arguments: [CHECK] if arguments.get(CHECK) is True else ["renew", "deliver"],
    reached=handed,
)
NOT_RUNNING: Final = (
    "{name}: the controller's fleet holds no running VM of that name, so the controller's GitHub token was not"
    " delivered there"
)
MINTS: Final = (
    "{name}: the fleet's GitHub App mints this VM's token, so the controller's GitHub token is not delivered there: a"
    " mint ({mint}) gives it one"
)
MINTS_ASKED: Final = (
    "{name}: an agent made this VM, and the fleet's GitHub App mints its token: one comes within {minutes} minutes"
    " while it runs"
)
UNKEPT: Final = (
    "no GitHub login is kept on the controller: sign in to GitHub on it, at Credentials on its page, the owner at"
    " GitHub's page"
)
AGAIN: Final = "sign in to GitHub on the controller again, at Credentials on its page, the owner at GitHub's page"
REFUSED: Final = f"GitHub no longer takes the controller's GitHub login: {AGAIN}"
SIGNED: Final = "signed in to GitHub, and the controller keeps the login: {next}"
GIVEN: Final = (
    "each running VM is given its token now or by the next renewal, which runs every {minutes} minutes, and one that is"
    " off once it runs"
)
GIVEN_BY_APP: Final = "the fleet's GitHub App mints each VM's token, so no VM is given this one"
AGENTS_UNGIVEN: Final = "; a VM an agent made has none until you sign that VM in to GitHub"
GIVEN_OFF: Final = "github_auth is off, so no VM is given its token"
DEAD: Final = (
    "{machine}: gh there holds a GitHub token of the controller's that GitHub no longer takes: a renewal that delivers"
    " ({renew} with deliver) gives it the current one"
)
DEAD_MINTED: Final = (
    "{machine}: gh there holds a token the GitHub App minted that GitHub no longer takes: a mint now ({mint}) gives it"
    " a new one"
)
UNDELIVERED: Final = (
    "{machine}: the controller's GitHub token was not delivered there: the next renewal delivers it, or one now that"
    " delivers ({renew} with deliver)"
)
OFFERED: Final = MappingProxyType(
    {
        "took": "gh there holds the controller's GitHub token",
        "kept": "gh there keeps a login of the machine's own, and the controller's GitHub token is not given",
        "off": "github_auth is off for the machine: nothing is given",
        "failed": "the controller's GitHub token was not delivered",
    }
)

Machines = Callable[["Context"], Awaitable[Sequence["Running"]]]


class Reached(Protocol):
    """A machine reached by its identity, refused where name is given and is not its, at place where one is given
    (main.Reach.machine)."""

    def __call__(
        self, ctx: Context, identity: str, name: str | None = None, place: Mapping[str, object] | None = None
    ) -> Awaitable[Machine]: ...


@dataclass(frozen=True)
class Running:
    """A machine the service handed the renewal running: its name and identity, and its reach, asked only where the
    token is due there, within the delivery."""

    name: str
    identity: str
    reach: Callable[[], Awaitable[Machine]]


Scopes = Callable[["Context"], Awaitable[Sequence[str]]]
Opted = Callable[["Context"], Awaitable[bool]]


class SignInAgain(Exception):
    """No login GitHub takes is kept: the owner signs in to GitHub on the controller again."""


class NoLongerTaken(SignInAgain):
    """GitHub refuses the login kept, whose token ends at ends where a check read it."""

    def __init__(self, said: str, ends: str = "") -> None:
        super().__init__(said)
        self.ends = ends


class Failed(Exception):
    """A renewal that did not end as it should, said in one sentence."""


async def unwired(ctx: Context) -> Sequence[Running]:
    """No machine listed: Renew's own default, which works() never leaves it, refusing before gh runs."""
    raise Failed("no running machine is reached from a job yet, so nothing is refreshed that could not be delivered")


async def fleet_scopes(ctx: Context) -> Sequence[str]:
    """The fleet's github_login_scopes, from the fleet's layer the job was handed (Context.settings)."""
    found = ctx.settings().get("github_login_scopes")
    return [str(one) for one in found] if isinstance(found, list) else []


async def opted_in(ctx: Context) -> bool:
    """Whether the fleet's github_app is on, from the fleet's layer the job was handed (Context.settings)."""
    return ctx.settings().get("github_app") is True


async def auth_on(ctx: Context) -> bool:
    """Whether the fleet signs gh in on its VMs (github_auth), from the fleet's layer the job was handed."""
    return ctx.settings().get("github_auth") is not False


async def opted_now(ctx: Context) -> bool:
    """Whether the fleet's github_app is on as the service reads it now (Context.fleet_opted), never as handed."""
    return await ctx.fleet_opted()


async def still_taken(ctx: Context) -> str:
    """GitHub asked whether it still takes the login kept (github_check.py), nothing renewed or delivered."""
    from claude_vm.control.job import github_check

    return await github_check.work(ctx)


@dataclass(frozen=True)
class Facts:
    """What a renewal reads of the controller's fleet beyond its layer, as the service reads it at the job's start and
    hands it in the job's inputs (FACTS): each running machine by its name and identity, with its place (Opened.place),
    None where the service found none; the identity of each an agent made, running or not (agents); and of each a
    person signed in to GitHub (signed, service/credentials.py)."""

    running: tuple[tuple[str, str, Mapping[str, object] | None], ...] = ()
    agents: tuple[str, ...] = ()
    signed: tuple[str, ...] = ()

    @property
    def left_out(self) -> frozenset[str]:
        """The machines no login of the owner's goes to: each an agent made that no person signed in."""
        return frozenset(self.agents) - frozenset(self.signed)

    def said(self) -> dict[str, object]:
        listed = [{"name": name, "identity": identity, "place": place} for name, identity, place in self.running]
        return {"running": listed, "agents": list(self.agents), "signed": list(self.signed)}


FACTS: Final = "renewal"
UNREAD: Final = Facts()
UNFACTED: Final = "the service handed the renewal no facts of the fleet in their form"
ELSEWHERE: Final = "the machine reached is not the one the fleet names running"


def facts(ctx: Context) -> Facts:
    """The fleet's facts the service handed the renewal in its inputs; Failed where they are out of their form."""
    said = ctx.input(FACTS)
    running = said.get("running") if isinstance(said, dict) else None
    each = running if isinstance(running, list) else [None]
    listed = [(one.get("name"), one.get("identity"), one.get("place")) if isinstance(one, dict) else () for one in each]
    held = [
        (one[0], one[1], one[2])
        for one in listed
        if one and isinstance(one[0], str) and isinstance(one[1], str) and (one[2] is None or isinstance(one[2], dict))
    ]
    agents, signed = (said.get(name) if isinstance(said, dict) else None for name in ("agents", "signed"))
    if len(held) != len(each) or not (_identities(agents) and _identities(signed)):
        raise Failed(UNFACTED)
    return Facts(tuple(held), tuple(agents), tuple(signed))


def _identities(given: object) -> TypeIs[list[str]]:
    return isinstance(given, list) and all(isinstance(one, str) for one in given)


def running(machine: Reached) -> Machines:
    """The running machines the service handed the renewal, each to be reached by machine by its identity and name at
    the place handed with it, an empty one where none was."""

    async def listed(ctx: Context) -> Sequence[Running]:
        def reach(identity: str, name: str, place: Mapping[str, object] | None) -> Callable[[], Awaitable[Machine]]:
            return lambda: machine(ctx, identity, name, place={} if place is None else place)

        return [Running(name, identity, reach(identity, name, place)) for name, identity, place in facts(ctx).running]

    return listed


async def reached(
    ctx: Context, due: Sequence[Running], called: Mapping[str, str] | None = None
) -> tuple[list[Machine], list[str]]:
    """Each machine of due reached, and the identities of those its reach refused or reached as another, each said as
    a failed delivery with its next step (review 632's M2): one machine's failure, never the renewal's."""
    found: list[Machine] = []
    failed: list[str] = []
    for each in due:
        try:
            on = await each.reach()
            why = "" if on.machine == each.identity else ELSEWHERE
        except Exception as error:
            on, why = None, one_line(str(error) or type(error).__name__, 400)
        if on is not None and not why:
            found.append(on)
            continue
        failed.append(each.identity)
        named = _named(called, each.identity)
        ctx.emit("github.delivered", each.identity, OFFERED["failed"], outcome="failed", **named)
        ctx.emit("next", each.identity, undelivered_said(each.identity), why=why)
    return found, failed


@dataclass(frozen=True)
class Renew:
    """The kind's work: gh by its path, the running machines a delivery reaches, each a layer-2 context riding the
    job's control directory, the fleet's github_login_scopes, github_app and github_auth, each by default as the
    service handed them at the job's start (Facts, the layer), what a check alone asks GitHub, and how long gh's token
    and the device flow may take."""

    gh: str = GH
    machines: Machines = unwired
    scopes: Scopes = fleet_scopes
    opted: Opted = opted_in
    auth: Opted = auth_on
    check: Callable[[Context], Awaitable[str]] = still_taken
    wait: float = WAIT
    flow: float = FLOW

    async def __call__(self, ctx: Context) -> str:
        signin, deliver = asked(ctx.arguments)
        try:
            return await (self.check(ctx) if ctx.arguments.get(CHECK) else self._asked(ctx, signin, deliver))
        except SignInAgain as again:
            refused = {"refused": True, "expires": again.ends} if isinstance(again, NoLongerTaken) else {}
            ctx.emit("signin", CONTROLLER, str(again), provider="github", state="wanted", **refused)
            raise

    async def _asked(self, ctx: Context, signin: bool, deliver: bool) -> str:
        from claude_vm.control.job import github_app

        named = narrowed(ctx.arguments)
        owed = deliver or named is not None
        app = await self.opted(ctx)
        asking = scoped(await self.scopes(ctx)) if signin else ()
        fleet = facts(ctx)
        listed = [each for each in await self.machines(ctx) if each.identity not in fleet.left_out]
        ending = signed(await self.auth(ctx), app, bool(fleet.left_out)) if signin else ""
        unlisted = [] if named is None else [name for name in named if name not in {each.name for each in listed}]
        listed = [each for each in listed if named is None or each.name in named]
        for name in unlisted:
            ctx.emit("github.delivered", None, NOT_RUNNING.format(name=name), outcome="failed", name=name)
        now = [each for each in listed if each.identity in fleet.agents] if app and named is not None else []
        for each in now:
            said = MINTS_ASKED.format(name=each.name, minutes=github_app.PERIOD // 60)
            ctx.emit("github.delivered", None, said, outcome="minted", name=each.name)
        if now and len(now) == len(listed) and not unlisted and not signin:
            return "succeeded"
        minted = [each.name for each in listed if each not in now] if app and named is not None else []
        for name in minted:
            said = MINTS.format(name=name, mint=names.MINT_GITHUB)
            ctx.emit("github.delivered", None, said, outcome="failed", name=name)
        unlisted = [*unlisted, *minted]
        home = _home(private(ctx))
        try:
            return await self._renewed(
                ctx,
                home,
                asking=asking,
                ending=ending,
                deliver=deliver,
                listed=listed,
                app=app,
                unlisted=unlisted,
                owed=owed,
            )
        finally:
            _removed(home)

    async def _renewed(
        self,
        ctx: Context,
        home: Path,
        *,
        asking: Sequence[str],
        ending: str,
        deliver: bool,
        listed: Sequence[Running],
        app: bool,
        unlisted: Sequence[str] = (),
        owed: bool,
    ) -> str:
        """The login refreshed and kept, then delivered where due: "succeeded" once the token is kept, each machine not
        given it said with its next step, the run failed for those only where its delivery was asked (owed: deliver or
        names, never the scheduler's row, live check F10); SignInAgain or Failed where the login itself fails."""
        before = None
        if asking:
            await self._signed_in(ctx, home, asking)
        else:
            held = await _kept(ctx, store.GITHUB_LOGIN)
            if held is None:
                raise SignInAgain(UNKEPT)
            if await marked(ctx, held):
                raise NoLongerTaken(REFUSED)
            before = held.reveal()
            _held_refresh(ctx, before)
            _written(home, before)
        with ctx.shielded():
            token, changed, fresh, expires = await self._refreshed(ctx, home, before)
        if asking:
            ctx.emit("signin", CONTROLLER, ending, provider="github", state="signed_in")
        if ctx.stopping.is_set():
            return "cancelled"
        record = await _kept(ctx, store.GITHUB_DELIVERED)
        settled = given(record.reveal() if record is not None else "", token)
        due = [each for each in listed if not app and (deliver or each.identity not in settled)]
        left = frozenset[str]() if app else settled
        if not (changed or fresh or due or left != settled or unlisted):
            ctx.emit(RENEWED, CONTROLLER, "nothing to refresh", refreshed=False, expires=expires)
            return "succeeded"
        ctx.emit(RENEWED, CONTROLLER, f"token kept, expiring {expires}", refreshed=changed, expires=expires)
        called = {each.identity: each.name for each in listed}
        found, unreached = await reached(ctx, due, called)
        if ctx.stopping.is_set():
            return "cancelled"
        done, failed = await delivered(ctx, found, token, called=called)
        failed = [*unlisted, *unreached, *failed]
        if left | done != settled:
            await ctx.put(store.GITHUB_DELIVERED, Secret(recorded(token, left | done)))
        if failed and owed:
            raise Failed(f"the token was not delivered to {', '.join(failed)}")
        return "succeeded"

    async def _refreshed(self, ctx: Context, home: Path, before: str | None) -> tuple[Secret, bool, bool, str]:
        status, out, err = await self._gh(ctx, home, TOKEN, self.wait)
        after = _read(home)
        if after is not None:
            _held_refresh(ctx, after)
        if status != 0:
            if before is not None and after is not None and after != before and not credential(after):
                await ctx.put(store.GITHUB_REFUSED, Secret(digest(before)))
                raise NoLongerTaken(REFUSED)
            raise Failed(f"gh auth token exited {status}: {one_line(plain_text(err), 400) or 'no output'}")
        said = out.strip()
        if after is None or not WORD.fullmatch(said):
            raise Failed("gh auth token gave no token, or left no login")
        token = ctx.hold(said)
        kept = await _kept(ctx, store.GITHUB_ACCESS)
        changed, fresh, expires = after != before, kept is None or kept.reveal() != said, expiry(after)
        if changed:
            await ctx.put(store.GITHUB_LOGIN, Secret(after))
        if changed or fresh:
            await ctx.put(store.GITHUB_ACCESS, token)
            await ctx.put(store.GITHUB_EXPIRES, Secret(expires))
        return token, changed, fresh, expires

    async def _signed_in(self, ctx: Context, home: Path, asking: Sequence[str]) -> None:
        import asyncio

        argv = [self.gh, *SIGN_IN, "--scopes", ",".join(asking)]
        process = await ctx.start(argv, env=environment(home), output=True)
        try:
            said = await asyncio.wait_for(_observed(ctx, process), self.flow)
        except TimeoutError:
            raise SignInAgain("the sign-in to GitHub was not completed in its code's life: start it again") from None
        finally:
            await _ended(process)
        if process.returncode != 0 or _read(home) is None:
            raise SignInAgain(f"gh's sign-in to GitHub failed: {one_line(plain_text(said), 400) or 'no output'}")

    async def _gh(self, ctx: Context, home: Path, words: Sequence[str], wait: float) -> tuple[int, str, str]:
        import asyncio

        process = await ctx.start([self.gh, *words], env=environment(home), output=True)
        try:
            out, err = await asyncio.wait_for(process.communicate(), wait)
        except TimeoutError:
            raise Failed(f"gh {' '.join(words[:2])} gave no answer within {wait:g} seconds") from None
        finally:
            await _ended(process)
        return process.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


async def marked(ctx: Context, held: Secret) -> bool:
    """Whether the key holder keeps GitHub's refusal of the login held, which a renewal found."""
    refused = await _kept(ctx, store.GITHUB_REFUSED)
    return refused is not None and refused.reveal() == digest(held.reveal())


def signed(auth: bool, app: bool, left_out: bool = False) -> str:
    """What a sign-in says once its login is kept: when the VMs are given its token, or that none is, where the fleet's
    github_auth (auth) is off or its GitHub App opt-in (app) is on; and where the fleet has a VM left out
    (Facts.left_out), that one an agent made waits for a person."""
    if not auth:
        return SIGNED.format(next=GIVEN_OFF)
    given = GIVEN_BY_APP if app else GIVEN.format(minutes=PERIOD // 60)
    return SIGNED.format(next=given + (AGENTS_UNGIVEN if left_out else ""))


def asked(arguments: Mapping[str, object]) -> tuple[bool, bool]:
    """Whether a renewal signs in first, and whether it delivers though nothing was refreshed (its names beside them,
    narrowed), a check asked alone; Failed for any other."""
    flags = ("signin", "deliver", CHECK)
    flagged = all(isinstance(arguments.get(name, False), bool) for name in flags)
    if not set(arguments) <= set(ASKED) or not isinstance(arguments.get("names", ""), str) or not flagged:
        raise Failed(f"{names.RENEW_GITHUB} takes signin and deliver, each true or false, and names, a text, alone")
    if arguments.get(CHECK) and len(arguments) > 1:
        raise Failed(f"{names.RENEW_GITHUB} takes check, true or false, with nothing beside it")
    return bool(arguments.get("signin", False)), bool(arguments.get("deliver", False))


def narrowed(arguments: Mapping[str, object]) -> tuple[str, ...] | None:
    """The VMs' names a renewal is narrowed to (card L21l: login --only github at a client), each once and in order;
    None for every running machine; Failed where names is given out of its form."""
    from claude_vm.schema import patterns

    given = arguments.get("names")
    if given is None:
        return None
    named = given.split(",") if isinstance(given, str) else []
    if not named or not all(patterns.full("vm_name", name) for name in named):
        raise Failed(f"{names.RENEW_GITHUB} takes names as VMs' names joined by commas")
    return tuple(dict.fromkeys(named))


def scoped(fleet: Sequence[str]) -> tuple[str, ...]:
    """The scopes the controller's sign-in asks on top of gh's own: BROKERED, then the fleet's, each once; Failed for
    a scope that is no word of GitHub's."""
    if isinstance(fleet, str) or not all(isinstance(scope, str) and SCOPE.fullmatch(scope) for scope in fleet):
        raise Failed("github_login_scopes is a list of GitHub's scopes, each lower-case letters, _ and :")
    return tuple(dict.fromkeys((*BROKERED, *fleet)))


def environment(home: Path) -> dict[str, str]:
    """gh's whole environment: its config and state in home, the state writable for its refresh.lock, no telemetry
    and no notifier, nothing of the job's own."""
    return {
        "HOME": str(home),
        "GH_CONFIG_DIR": str(home / CONFIG),
        "GH_TELEMETRY": "false",
        "GH_NO_UPDATE_NOTIFIER": "1",
        "GH_NO_EXTENSION_UPDATE_NOTIFIER": "1",
        "GH_PROMPT_DISABLED": "1",
        "NO_COLOR": "1",
        "LANG": "C.UTF-8",
        "PATH": PATH,
    }


def digest(login: str) -> str:
    """What a refused login, or a token offered, is kept as: its SHA-256, never the value."""
    return hashlib.sha256(login.encode()).hexdigest()


def asking(ctx: Context, held: Secret) -> tuple[Secret, str]:
    """The token the login held holds itself, held for redaction, and when it ends, as expiry reads it; Failed where
    it holds none or records no end."""
    login = held.reveal()
    ends, user = expiry(login), _user(login)
    refreshable = user.get("refreshable_oauth_token")
    token = refreshable.get("access_token") if isinstance(refreshable, dict) else None
    if not isinstance(token, str) or not WORD.fullmatch(token):
        raise Failed("gh's login holds no token to ask GitHub with")
    return ctx.hold(token), ends


def given(record: str, token: Secret) -> frozenset[str]:
    """The machines record says token's delivery ended for (took, kept or off); none where it is another token's."""
    first, _, rest = record.partition("\n")
    return frozenset(rest.split("\n")) - {""} if first == digest(token.reveal()) else frozenset()


def recorded(token: Secret, machines: frozenset[str]) -> str:
    """The record of machines whose delivery of token ended: its digest, then each machine's key, a line each."""
    return "\n".join((digest(token.reveal()), *sorted(machines)))


def _user(login: str) -> Mapping[str, object]:
    """The active user's entry of gh's hosts.yml for github.com; {} where there is none."""
    import yaml

    try:
        hosts = yaml.safe_load(login)
    except yaml.YAMLError:
        return {}
    host = hosts.get(HOST) if isinstance(hosts, dict) else None
    users = host.get("users") if isinstance(host, dict) else None
    user = host.get("user") if isinstance(host, dict) else None
    entry = users.get(user) if isinstance(users, dict) and isinstance(user, str) else None
    return entry if isinstance(entry, dict) else {}


def credential(login: str) -> bool:
    """Whether gh's hosts.yml still holds a token of its active user, the one gh deletes where GitHub refuses it."""
    user = _user(login)
    refreshable = user.get("refreshable_oauth_token")
    return bool(user.get("oauth_token")) or (isinstance(refreshable, dict) and bool(refreshable.get("access_token")))


def expiry(login: str) -> str:
    """The expiry gh recorded for the token of login, as gh wrote it; Failed where it recorded none."""
    refreshable = _user(login).get("refreshable_oauth_token")
    said = refreshable.get("expires_at") if isinstance(refreshable, dict) else None
    if not isinstance(said, str) or not EXPIRY.fullmatch(said):
        raise Failed("gh's login records no expiry for its token: it is not an expiring login")
    return said


def _held_refresh(ctx: Context, login: str) -> None:
    refreshable = _user(login).get("refreshable_oauth_token")
    refresh = refreshable.get("refresh_token") if isinstance(refreshable, dict) else None
    if isinstance(refresh, str) and refresh:
        ctx.hold(refresh)


class _Offer:
    """One of layer 2's steps run as it is, what its probe found kept: what the delivery says the machine did."""

    def __init__(self, step: AnyStep) -> None:
        self.step, self.name, self.part = step, step.name, step.part
        self.state: State | None = None

    async def probe(self, ctx: Machine) -> State:
        self.state = await self.step.probe(ctx)
        return self.state

    async def apply(self, ctx: Machine, state: State) -> bool:
        return await self.step.apply(ctx, state)

    def difference(self, state: State) -> Difference | None:
        return self.step.difference(state)


def offered(state: State | None, ran: Ran) -> str:
    """What a machine did with the token offered: took (gh holds it), kept (a login of the machine's own stays), or
    failed."""
    if ran.outcome != "succeeded" or state is None:
        return "failed"
    found, want, acts = state.found, state.want, state.acts
    if found.held and want.digest and found.stored == want.digest:
        return "took"
    if acts.sign_in:
        return "took" if any(did for _, did in ran.changed) else "failed"
    return "kept" if acts.case == "beside" else "failed"


async def delivered(
    ctx: Context,
    due: Sequence[Machine],
    token: Secret,
    said: Callable[[str], str] | None = None,
    *,
    minted: bool = False,
    called: Mapping[str, str] | None = None,
) -> tuple[frozenset[str], list[str]]:
    """token offered to gh on each machine of due by layer 2's github-auth step, as github_token under the method auto
    whatever the machine's own (minted: the GitHub App's, under its opt-in), never to one whose github_auth is off;
    each machine's base run registered with the job first; the machines whose delivery ended, and those it failed on,
    each with its next step, said's or a renewal's."""
    from claude_vm.guest.layer2 import step
    from claude_vm.guest.layer2.github import APP, METHOD, MINTED, SECRET, GitHubAuth

    ended: set[str] = set()
    failed: list[str] = []
    registered: list[Run] = []
    for machine in due:
        if machine.settings.get("github_auth", True) is False:
            named = _named(called, machine.machine)
            ctx.emit("github.delivered", machine.machine, OFFERED["off"], outcome="off", **named)
            ended.add(machine.machine)
            continue
        if not any(run is machine.job for run in registered):
            ctx.register(machine.job)
            registered.append(machine.job)
        offer = _Offer(step.held(GitHubAuth()))
        own = {"vm_name": (called or {}).get(machine.machine) or machine.machine, "host_flag": ""}
        settings = {**own, **machine.settings, "github_auth": True, METHOD: "auto", SECRET: token}
        settings.update({APP: True, MINTED: True} if minted else {})
        ran = await step.run_steps(replace(machine, settings=settings), [offer])
        did = offered(offer.state, ran)
        text = f"{OFFERED[did]}: {one_line(ran.why, 300).rstrip('.')}" if did == "failed" and ran.why else OFFERED[did]
        ctx.emit("github.delivered", machine.machine, text, outcome=did, **_named(called, machine.machine))
        if did != "failed":
            ended.add(machine.machine)
            continue
        failed.append(machine.machine)
        step_said = (said or undelivered_said)(machine.machine)
        ctx.emit("next", machine.machine, step_said, **({"why": ran.why} if ran.why else {}))
    return frozenset(ended), failed


def _named(called: Mapping[str, str] | None, identity: str) -> dict[str, str]:
    """A delivery event's VM name, where the renewal knows it (called, by identity), for a client to say it by."""
    name = (called or {}).get(identity)
    return {"name": name} if name else {}


def deliver_said(machine: str) -> str:
    """The step for machine whose delivered token GitHub no longer takes: a delivery, never gh's own refresh there."""
    return DEAD.format(machine=machine, renew=names.RENEW_GITHUB)


def undelivered_said(machine: str) -> str:
    """The step for machine a delivery failed on: the next renewal, or one that delivers now."""
    return UNDELIVERED.format(machine=machine, renew=names.RENEW_GITHUB)


def mint_said(machine: str) -> str:
    """The step for machine whose minted token GitHub no longer takes, under the GitHub App opt-in: a mint now."""
    return DEAD_MINTED.format(machine=machine, mint=names.MINT_GITHUB)


def dead(machine: str, found: Found, *, app: bool) -> str | None:
    """deliver_said, or mint_said where the fleet's GitHub App opt-in (app) is on, where gh on machine holds the token
    this product delivered and GitHub refuses it, by gh's state alone, whose JSON exits 0 on a dead token; None
    otherwise."""
    if not (found.refused and found.ours):
        return None
    return mint_said(machine) if app else deliver_said(machine)


def item(machine: str, found: Found, *, app: bool) -> Item | None:
    """The attention item of a machine whose delivered token is dead (dead), or None."""
    from claude_vm.control.service import attention

    said = dead(machine, found, app=app)
    if said is None:
        return None
    return attention.Item("github.dead", machine, {**attention.line("problem", said), "vm": machine})


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a renewal's job is opened with (starter.Grants): its kind, for the controller."""
    return (names.RENEW_GITHUB, CONTROLLER) if method == names.RENEW_GITHUB else None


async def _kept(ctx: Context, name: str) -> Secret | None:
    try:
        return await ctx.secret(name)
    except Answered as refused:
        if refused.code == "secret.unset":
            return None
        raise


async def _observed(ctx: Context, process: asyncio.subprocess.Process) -> str:
    import asyncio

    from claude_vm.guest.signin import github as signin

    said: list[str] = []
    shown = False

    async def lines(stream: asyncio.StreamReader | None) -> None:
        nonlocal shown
        while stream is not None and (line := await stream.readline()):
            said.append(line.decode(errors="replace"))
            code, pages = signin.CODE.search("".join(said)), signin.PAGES.findall("".join(said))
            if code is not None and pages and not shown:
                shown = True
                page = signin.PAGE if signin.PAGE in pages else signin.WITHHELD
                text = f"enter {code.group(0)} at {page}"
                ctx.emit("signin", CONTROLLER, text, provider="github", code=code.group(0), page=page, state="waiting")

    await asyncio.gather(lines(process.stdout), lines(process.stderr))
    await process.wait()
    return "".join(said)


async def _ended(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()


def private(ctx: Context) -> Path:
    """The job's own folder, which no other job may read: its HOME, its unit's runtime directory, and every child's."""
    return Path(ctx.home)


def _home(folder: Path) -> Path:
    for part in FOLDERS:
        os.makedirs(folder / part, FOLDER_MODE, exist_ok=True)
        found = os.lstat(folder / part)
        if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():
            raise Failed(f"{part} in the job's home is not a folder of the job's")
        os.chmod(folder / part, FOLDER_MODE)
    return folder


def _written(home: Path, login: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    handle = os.open(home / CONFIG / HOSTS, flags, MODE)
    with os.fdopen(handle, "w", encoding="utf-8") as written:
        written.write(login)


def _read(home: Path) -> str | None:
    try:
        handle = os.open(home / CONFIG / HOSTS, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    with os.fdopen(handle, "rb") as stream:
        said = stream.read(LOGIN_MOST + 1)
    if len(said) > LOGIN_MOST:
        raise Failed(f"gh's hosts.yml is past {LOGIN_MOST} bytes")
    try:
        return said.decode()
    except UnicodeDecodeError:
        raise Failed("gh's hosts.yml is not text") from None


def _removed(home: Path) -> None:
    import shutil

    for part in OWN:
        shutil.rmtree(home / part, ignore_errors=True)
    for part in PARENTS:
        with contextlib.suppress(OSError):
            os.rmdir(home / part)
