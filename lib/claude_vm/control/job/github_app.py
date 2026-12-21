"""The kind names.MINT_GITHUB, the GitHub App opt-in: a token of the App's installation narrowed to one machine's
repositories, its own list else github_projects, reading them alone unless its record gives it push, minted with a JWT
the key holder signs by the App's key, which never leaves it, and offered to gh on that machine by layer 2's
github-auth step in the same job (§16.11)."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import github
from claude_vm.control.keys import store
from claude_vm.control.service import jobs
from claude_vm.control.service.api import Refused as Answered

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.guest.layer2.step import Context as Machine
    from claude_vm.secret import Secret
    from claude_vm.vendors.github import GitHub, Minted

API: Final = "https://api.github.com"
ASKED: Final = ("machine", "place")
LIFE: Final = 3600
PERIOD: Final = LIFE // 3
NOT_FOUND: Final = 404
UNPROCESSABLE: Final = 422
NAME: Final = re.compile(r"[A-Za-z0-9._-]{1,100}")
OWNER: Final = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
PLAN: Final = jobs.Plan(
    lambda arguments: {lock(str(arguments.get("machine"))): jobs.Mode.EXCLUSIVE},
    lambda arguments: ["mint", "deliver"],
)
UNLISTED: Final = (
    "{machine} has no list of repositories, its own or github_projects: the GitHub App mints a token narrowed to one,"
    " never one for every repository it reaches"
)
UNOWNED: Final = "github_username names no GitHub account for {machine}: the GitHub App's installation is found by it"
UNKEPT: Final = (
    f"no GitHub App is kept on the controller: make it ({names.MAKE_GITHUB_APP}), the owner at GitHub's page, which"
    " keeps its ID as github_app_id and its private key as github_app_key in the key holder, then mint again"
)
UNINSTALLED: Final = (
    "the GitHub App is not installed on {owner}'s account, which github_username names for {machine}: install it"
    " there, on the repositories {machine} lists, then mint again"
)
UNHELD: Final = (
    "the GitHub App's installation on {owner}'s account does not hold every repository {machine} lists: add them to"
    " the installation, or take them out of the list, then mint again"
)
UNGRANTED: Final = (
    "the GitHub App's installation on {owner}'s account does not grant contents: write, which {machine}'s push asks:"
    " grant it on the App and accept it on the installation, or take {machine}'s push back (deploy {machine} --push"
    " off), then mint again"
)
UNOPTED: Final = (
    "the GitHub App opt-in is off (github_app): the controller's GitHub login is each machine's token, so nothing is"
    " minted for {machine}; turn github_app on to mint"
)
TURNED: Final = (
    "the GitHub App opt-in was turned off while {machine}'s token was minted: it is delivered to no machine, and the"
    " controller's GitHub login is its token from the next renewal"
)
UNDELIVERED: Final = (
    "{machine}: the token the GitHub App minted for it was not delivered: a mint now ({mint}) gives it another"
)

Reached = Callable[["Context"], Awaitable["Machine"]]
Client = Callable[["Machine"], "GitHub"]


async def unwired(ctx: Context) -> Machine:
    """No machine reached: what the job's table is given until the fleet's riders on Context.control are wired."""
    raise github.Failed("no machine is reached from a job yet, so no token is minted that could not be delivered")


def lock(identity: str) -> str:
    """The resource a mint for the machine identity holds, exclusive of another mint for it alone (§16.11)."""
    return f"github-app:{identity}"


def opened(machine: Machine) -> GitHub:
    """The GitHub App's API for machine's settings (api)."""
    return api(machine.settings, machine.env)


def api(settings: Mapping[str, object], env: Mapping[str, str]) -> GitHub:
    """The GitHub App's API, github_app_api_url, through the proxy network_proxy chooses for it."""
    from claude_vm.vendors import proxy
    from claude_vm.vendors.github import GitHub

    url = str(settings.get("github_app_api_url") or API).rstrip("/")
    tls_ca_file = settings.get("tls_ca_file") or None
    try:
        chosen = proxy.choose(str(settings.get("network_proxy") or proxy.ENVIRONMENT), env, url)
        return GitHub(url, tls_ca_file=str(tls_ca_file) if tls_ca_file else None, proxy=chosen)
    except ValueError as error:
        raise github.Failed(f"GitHub's API at {url} is not reached from the controller: {error}") from None


@dataclass(frozen=True)
class Mint:
    """The kind's work: the one machine the mint names, as a layer-2 context riding the job's control directory, the
    client of GitHub's API for it, and the fleet's github_app, read as handed before the mint (opted) and asked of the
    service afresh before it delivers (again), without which nothing is minted or delivered."""

    machine: Reached = unwired
    client: Client = opened
    opted: github.Opted = github.opted_in
    again: github.Opted = github.opted_now

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        identity = asked(ctx.arguments)
        if not await self.opted(ctx):
            raise github.Failed(UNOPTED.format(machine=identity))
        reached = await self.machine(ctx)
        if reached.machine != identity:
            raise github.Failed("the machine reached is not the one the mint names")
        if reached.settings.get("github_auth", True) is False:
            ctx.emit("github.delivered", identity, github.OFFERED["off"], outcome="off")
            return "succeeded"
        owner, repositories = listed(identity, reached.settings)
        jwt = await _signed(ctx)
        minted = await asyncio.to_thread(self._minted, reached, jwt, owner, repositories, pushes(reached.settings))
        token = ctx.hold(minted.token.reveal())
        if ctx.stopping.is_set():
            return "cancelled"
        may = "pushing to" if minted.push else "reading"
        said = f"a token {may} {', '.join(minted.repositories)}, expiring {minted.expires}"
        listing = list(minted.repositories)
        ctx.emit("github.minted", identity, said, repositories=listing, push=minted.push, expires=minted.expires)
        if not await self.again(ctx):
            raise github.Failed(TURNED.format(machine=identity))
        _, failed = await github.delivered(ctx, [reached], token, undelivered_said, minted=True)
        if failed:
            raise github.Failed(f"the token was not delivered to {', '.join(failed)}")
        return "succeeded"

    def _minted(self, reached: Machine, jwt: Secret, owner: str, repositories: tuple[str, ...], push: bool) -> Minted:
        from claude_vm.vendors.github import GitHubError, Refused
        from claude_vm.vendors.transport import TransportError

        said = {"owner": owner, "machine": reached.machine}
        try:
            with self.client(reached) as hub:
                try:
                    installation = hub.installation(owner, jwt)
                except Refused as refused:
                    if refused.status == NOT_FOUND:
                        raise github.Failed(UNINSTALLED.format(**said)) from None
                    raise
                try:
                    return hub.minted(jwt, installation, repositories, push)
                except Refused as refused:
                    if refused.status != UNPROCESSABLE:
                        raise
                # §16.11
                ungranted = push and _reads(hub, jwt, installation, repositories)
                raise github.Failed((UNGRANTED if ungranted else UNHELD).format(**said))
        except (GitHubError, TransportError) as error:
            raise github.Failed(f"no token was minted for {reached.machine}: {error}") from None


def _reads(hub: GitHub, jwt: Secret, installation: int, repositories: tuple[str, ...]) -> bool:
    """Whether the installation mints a token reading repositories, where one pushing was refused 422: that token
    dropped unheld; False where it is refused 422 too."""
    from claude_vm.vendors.github import Refused

    try:
        hub.minted(jwt, installation, repositories, False)
    except Refused as refused:
        if refused.status != UNPROCESSABLE:
            raise
        return False
    return True


async def _signed(ctx: Context) -> Secret:
    try:
        return await ctx.signed(store.GITHUB_APP_KEY, await ctx.secret(store.GITHUB_APP_ID))
    except Answered as refused:
        if refused.code == "secret.unset":
            raise github.Failed(UNKEPT) from None
        raise


def asked(arguments: Mapping[str, object]) -> str:
    """The identity of the machine a mint names, with its place where the service gave one; Failed for any other
    arguments."""
    identity = arguments.get("machine")
    taken = {"machine"} <= set(arguments) <= set(ASKED)
    if not taken or not isinstance(identity, str) or not github.WORD.fullmatch(identity):
        raise github.Failed(f"{names.MINT_GITHUB} takes machine, a machine's identity, and its place alone")
    return identity


def listed(identity: str, settings: Mapping[str, object]) -> tuple[str, tuple[str, ...]]:
    """The account and the repositories a machine's token is narrowed to: its own list where it has one, else
    github_projects, less github_projects_exclude; Failed for none, or for a name or an account not GitHub's."""
    own = settings.get("vm_repos")
    chosen = settings.get("github_projects") if own is None else own
    chosen = () if chosen is None else chosen
    if isinstance(chosen, str) or not isinstance(chosen, (list, tuple)):
        raise github.Failed(f"the repositories of {identity} are a list of names")
    named = [name for name in chosen if isinstance(name, str) and NAME.fullmatch(name) and name not in (".", "..")]
    if len(named) != len(chosen):
        raise github.Failed(f"the repositories of {identity} are names of GitHub's, with no owner")
    excluded = settings.get("github_projects_exclude") or ()
    if isinstance(excluded, str) or not isinstance(excluded, (list, tuple)):
        raise github.Failed("github_projects_exclude is a list of names")
    named = [name for name in named if name not in excluded]
    if not named:
        raise github.Failed(UNLISTED.format(machine=identity))
    owner = settings.get("github_username")
    if not isinstance(owner, str) or not OWNER.fullmatch(owner):
        raise github.Failed(UNOWNED.format(machine=identity))
    return owner, tuple(dict.fromkeys(named))


def pushes(settings: Mapping[str, object]) -> bool:
    """Whether a machine's token may push: its record's push, which deploy --push writes, never a value of the
    machine's own; False, reading alone, where it gives none."""
    return settings.get("vm_push") is True


def undelivered_said(machine: str) -> str:
    """The step for machine a minted token's delivery failed on: a mint now."""
    return UNDELIVERED.format(machine=machine, mint=names.MINT_GITHUB)


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a mint's job is opened with (starter.Grants): its kind, for the machine it names."""
    return (names.MINT_GITHUB, asked(arguments)) if method == names.MINT_GITHUB else None


mint: Final = Mint()
