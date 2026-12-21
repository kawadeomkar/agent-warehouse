"""The kind names.RENEW_GITHUB: the owner's GitHub login, gh's hosts.yml kept in the key holder's store, refreshed by
the real gh in the job's private folder and put back only where gh exits 0, its token and expiry kept beside it and
offered to each running machine by layer 2's github-auth step in the same job, and at each run after to one it missed,
to none while the fleet's GitHub App opt-in is on; and the first sign-in, gh's device flow on the controller, its code
and page events of an observed sign-in (§16.11)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import signal
import stat
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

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
ASKED: Final = ("signin", "deliver")
WORD: Final = re.compile(r"[!-~]{1,255}")
EXPIRY: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z")
PLAN: Final = jobs.Plan(lambda arguments: {LOCK: jobs.Mode.EXCLUSIVE}, lambda arguments: ["renew", "deliver"])
UNKEPT: Final = (
    "no GitHub login is kept on the controller: sign in to GitHub on it, a renewal with signin, the owner at GitHub's"
    " page"
)
REFUSED: Final = (
    "GitHub refused the controller's GitHub login, whose refresh token was spent: sign in to GitHub on the controller"
    " again, a renewal with signin, the owner at GitHub's page"
)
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

Machines = Callable[["Context"], Awaitable[Sequence["Machine"]]]
Reached = Callable[["Context", str, "str | None"], Awaitable["Machine"]]
Scopes = Callable[["Context"], Awaitable[Sequence[str]]]
Opted = Callable[["Context"], Awaitable[bool]]


class SignInAgain(Exception):
    """No login GitHub takes is kept: the owner signs in to GitHub on the controller again."""


class Failed(Exception):
    """A renewal that did not end as it should, said in one sentence."""


async def unwired(ctx: Context) -> Sequence[Machine]:
    """No machine reached: what the job's table is given until the fleet's riders on Context.control are wired."""
    raise Failed("no running machine is reached from a job yet, so nothing is refreshed that could not be delivered")


async def unopted(ctx: Context) -> bool:
    """No opt-in read: what the job's table is given until the fleet's github_app reaches a job."""
    raise Failed("the fleet's github_app does not reach a job yet, so no machine's GitHub token is chosen")


@dataclass(frozen=True)
class Facts:
    """What a renewal reads of the controller's fleet, as the service reads it at the job's start and hands it in its
    folder (jobs.HANDED_IN): each running machine by its name and identity, github_login_scopes and github_app, each
    of the two None where the fleet gave none it read."""

    running: tuple[tuple[str, str], ...] = ()
    scopes: tuple[str, ...] | None = None
    opted: bool | None = None

    def said(self) -> bytes:
        running = [{"name": name, "identity": identity} for name, identity in self.running]
        return json.dumps({"running": running, "scopes": self.scopes, "opted": self.opted}, sort_keys=True).encode()


UNREAD: Final = Facts()
FACTS_MOST: Final = 1 << 18
UNFACTED: Final = "the service handed the renewal no facts of the fleet in their form"
UNSCOPED: Final = "the controller's fleet gave the renewal no github_login_scopes it read, so it signs in to nothing"
UNOPTED: Final = "the controller's fleet gave the renewal no github_app it read, so no machine's GitHub token is chosen"
ELSEWHERE: Final = "the machine reached is not the one the fleet names running"


def facts(ctx: Context) -> Facts:
    """The fleet's facts the service handed the renewal; Failed where they are out of their form."""
    try:
        said = json.loads(ctx.handed(FACTS_MOST))
    except ValueError:
        raise Failed(UNFACTED) from None
    said = said if isinstance(said, dict) else {}
    running, scopes, opted = said.get("running"), said.get("scopes"), said.get("opted")
    each = running if isinstance(running, list) else [None]
    listed = [(one.get("name"), one.get("identity")) if isinstance(one, dict) else (None, None) for one in each]
    pairs = [(name, identity) for name, identity in listed if isinstance(name, str) and isinstance(identity, str)]
    if len(pairs) != len(each) or not (scopes is None or _strings(scopes)) or not isinstance(opted, (bool, type(None))):
        raise Failed(UNFACTED)
    return Facts(tuple(pairs), None if scopes is None else tuple(scopes), opted)


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(one, str) for one in value)


async def fleet_scopes(ctx: Context) -> Sequence[str]:
    """The fleet's github_login_scopes, as the service handed them; Failed where it gave none it read."""
    said = facts(ctx).scopes
    if said is None:
        raise Failed(UNSCOPED)
    return said


async def fleet_opted(ctx: Context) -> bool:
    """The fleet's github_app, as the service handed it; Failed where it gave none it read."""
    said = facts(ctx).opted
    if said is None:
        raise Failed(UNOPTED)
    return said


def running(machine: Reached) -> Machines:
    """The running machines the service handed the renewal, each reached by machine by its identity and name; Failed
    where one reached is another."""

    async def reached(ctx: Context) -> Sequence[Machine]:
        made: list[Machine] = []
        for name, identity in facts(ctx).running:
            on = await machine(ctx, identity, name)
            if on.machine != identity:
                raise Failed(ELSEWHERE)
            made.append(on)
        return made

    return reached


@dataclass(frozen=True)
class Renew:
    """The kind's work: gh by its path, the running machines a delivery reaches, each a layer-2 context riding the
    job's control directory, the fleet's github_login_scopes and its github_app, each by default as the service handed
    them (Facts), and how long gh's token and the device flow may take."""

    gh: str = GH
    machines: Machines = unwired
    scopes: Scopes = fleet_scopes
    opted: Opted = fleet_opted
    wait: float = WAIT
    flow: float = FLOW

    async def __call__(self, ctx: Context) -> str:
        signin, deliver = asked(ctx.arguments)
        asking = scoped(await self.scopes(ctx)) if signin else ()
        reached = await self.machines(ctx)
        home = _home(private(ctx))
        try:
            return await self._renewed(ctx, home, asking=asking, deliver=deliver, reached=reached)
        finally:
            _removed(home)

    async def _renewed(
        self, ctx: Context, home: Path, *, asking: Sequence[str], deliver: bool, reached: Sequence[Machine]
    ) -> str:
        before = None
        if asking:
            await self._signed_in(ctx, home, asking)
        else:
            held = await _kept(ctx, store.GITHUB_LOGIN)
            if held is None:
                raise SignInAgain(UNKEPT)
            refused = await _kept(ctx, store.GITHUB_REFUSED)
            if refused is not None and refused.reveal() == digest(held.reveal()):
                raise SignInAgain(REFUSED)
            before = held.reveal()
            _held_refresh(ctx, before)
            _written(home, before)
        with ctx.shielded():
            token, changed, fresh, expires = await self._refreshed(ctx, home, before)
        if ctx.stopping.is_set():
            return "cancelled"
        record = await _kept(ctx, store.GITHUB_DELIVERED)
        settled = given(record.reveal() if record is not None else "", token)
        app = await self.opted(ctx)
        due = [each for each in reached if not app and (deliver or each.machine not in settled)]
        left = frozenset[str]() if app else settled
        if not (changed or fresh or due or left != settled):
            ctx.emit("github.renewed", CONTROLLER, "nothing to refresh", refreshed=False)
            return "succeeded"
        ctx.emit("github.renewed", CONTROLLER, f"token kept, expiring {expires}", refreshed=changed, expires=expires)
        done, failed = await delivered(ctx, due, token)
        if left | done != settled:
            await ctx.put(store.GITHUB_DELIVERED, Secret(recorded(token, left | done)))
        if failed:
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
                raise SignInAgain(REFUSED)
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
        ctx.emit("signin", CONTROLLER, "signed in to GitHub", provider="github", state="signed_in")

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


def asked(arguments: Mapping[str, object]) -> tuple[bool, bool]:
    """Whether a renewal signs in first, and whether it delivers though nothing was refreshed; Failed for any other."""
    if not set(arguments) <= set(ASKED) or not all(isinstance(arguments.get(name, False), bool) for name in ASKED):
        raise Failed(f"{names.RENEW_GITHUB} takes signin and deliver alone, each true or false")
    return bool(arguments.get("signin", False)), bool(arguments.get("deliver", False))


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
            ctx.emit("github.delivered", machine.machine, OFFERED["off"], outcome="off")
            ended.add(machine.machine)
            continue
        if not any(run is machine.job for run in registered):
            ctx.register(machine.job)
            registered.append(machine.job)
        offer = _Offer(step.held(GitHubAuth()))
        settings = {**machine.settings, "github_auth": True, METHOD: "auto", SECRET: token}
        settings.update({APP: True, MINTED: True} if minted else {})
        ran = await step.run_steps(replace(machine, settings=settings), [offer])
        did = offered(offer.state, ran)
        ctx.emit("github.delivered", machine.machine, OFFERED[did], outcome=did)
        if did != "failed":
            ended.add(machine.machine)
            continue
        failed.append(machine.machine)
        step_said = (said or undelivered_said)(machine.machine)
        ctx.emit("next", machine.machine, step_said, **({"why": ran.why} if ran.why else {}))
    return frozenset(ended), failed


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
