"""The kinds names.MAKE_GITHUB_APP and names.COMPLETE_GITHUB_APP: the owner's GitHub App made by GitHub's manifest
flow as two jobs, neither waiting on a person. The start leaves the state's digest in the key holder and says the
manifest whose redirect is the asking computer's loopback; the complete takes that state and GitHub's code as its
inputs, spends the start, converts the code and puts the App's ID and key in the key holder alone (§16.11)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import apikey, github, github_app
from claude_vm.control.keys import store
from claude_vm.control.service import jobs
from claude_vm.control.service.api import Own
from claude_vm.control.service.api import Refused as Answered
from claude_vm.secret import Secret

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.vendors.github import GitHub, Made

LOOPBACK: Final = "127.0.0.1"
BACK: Final = "/made"
LOCK: Final = "github-app"
EVENT: Final = "github.app"
GITHUB_API: Final = "api.github.com"
GITHUB_WEB: Final = "https://github.com"
ENTERPRISE_API: Final = "/api/v3"
HOOK: Final = "https://example.com/"
PERMISSIONS: Final = MappingProxyType({"contents": "write", "metadata": "read"})
REPLACE: Final = "replace"
DIGEST: Final = "digest"
PORT: Final = "port"
HANDED: Final = "redirect"
FRESH: Final = 3600
TAKE: Final = 10.0
STEP: Final = 0.1
CONVERT: Final = 8.0
DIGESTED: Final = re.compile(r"[0-9a-f]{64}")
TAKES: Final[Mapping[str, Own]] = MappingProxyType(
    {DIGEST: Own("value", DIGESTED.fullmatch, needed=True), PORT: Own("counted", needed=True), REPLACE: Own("flag")}
)
_STARTED: Final = re.compile(store.START)
PLAN: Final = jobs.Plan(lambda arguments: {LOCK: jobs.Mode.EXCLUSIVE}, lambda arguments: ["start"])
COMPLETE_PLAN: Final = jobs.Plan(lambda arguments: {LOCK: jobs.Mode.EXCLUSIVE}, lambda arguments: ["make", "keep"])
STARTED: Final = (
    "the GitHub App's making is started: the computer that asked serves the page that posts its manifest to {form},"
    " and GitHub sends the browser back to it within {minutes} minutes, which completes it ({complete})"
)
KEPT: Final = (
    "a GitHub App is kept on the controller already, and no other is made unless asked: an App deleted at GitHub, or"
    f" whose key is lost, is replaced by a start asked to replace one ({names.MAKE_GITHUB_APP} with {REPLACE}), whose"
    " complete puts the new App's ID and key over the kept ones"
)
ARGUMENTS: Final = (
    f"{names.MAKE_GITHUB_APP} takes {DIGEST}, a SHA-256 in hexadecimal, {PORT}, a port from 1 to 65535, and {REPLACE},"
    " true or false"
)
UNARGUED: Final = f"{names.COMPLETE_GITHUB_APP} takes no argument: its state with GitHub's code is its one input"
LEFT: Final = (
    ", so the App GitHub made is not kept: delete it at {web}/settings/apps, then start it again"
    f" ({names.MAKE_GITHUB_APP})"
)
UNHANDED: Final = "no state with GitHub's code was handed to this run within {seconds} s" + LEFT
NO_START: Final = "no start of the App's making waits for its complete" + LEFT
ANOTHER: Final = (
    "the state handed is not the last start's, so its code is not converted and that start still waits: an App GitHub"
    " made for this state is left at {web}/settings/apps, to delete there"
)
STALE: Final = "the last start is more than {minutes} minutes old, past the life of GitHub's code" + LEFT
UNSPENT: Final = "the start could not be spent in the key holder and its code is not converted" + LEFT
KEPT_SINCE: Final = "a GitHub App is kept on the controller, and the start did not ask to replace it" + LEFT
UNUSABLE: Final = "GitHub's API at {api} cannot be used from the controller ({why})"
UNSTARTED: Final = ": no App is made"
REFUSED: Final = (
    "GitHub refused the code its redirect brought ({status}), so no key of the App is kept: delete the App GitHub made"
    " at {web}/settings/apps, then make it again"
)
UNCONVERTED: Final = (
    "GitHub's conversion of the code its redirect brought failed ({why}), so no key of the App is kept: delete the App"
    " GitHub made at {web}/settings/apps, then make it again"
)
UNKEPT: Final = (
    "the GitHub App {slug} is made, but its key was not kept on the controller: delete it at"
    " {web}/settings/apps/{slug}, then make it again{again}"
)
AGAIN: Final = f" with {REPLACE}"
UNKEPT_ID: Final = (
    "the GitHub App {slug} is made and its key put in the key holder, but its ID was not kept, so no mint finds it:"
    " delete it at {web}/settings/apps/{slug}, then make it again; the key left is never read without an ID, and the"
    " next make puts its own over it"
)
UNREPLACED_ID: Final = (
    "the GitHub App {slug} is made and its key put in the key holder over the kept App's, but its ID was not kept, so"
    " no mint works until both are the new App's: delete it at {web}/settings/apps/{slug}, then make it again with"
    f" {REPLACE}"
)
MADE: Final = (
    "the GitHub App {slug} is made, its ID and key kept in the controller's key holder alone: install it at {install}"
    " on {where}, on the repositories the machines list"
)
ELSEWHERE: Final = (
    "; GitHub made it under {owner}, though github_username names {user}, and a private App is installed on its own"
    " account alone: set github_username to {owner}, or delete the App and make it again signed in as {user}"
)

Settings = Callable[["Context"], Awaitable[Mapping[str, object]]]
Client = Callable[[Mapping[str, object]], "GitHub"]


async def unsettled(ctx: Context) -> Mapping[str, object]:
    """No settings read: what the job's table is given until the fleet's settings reach a job (the wiring's)."""
    raise github.Failed("the fleet's settings do not reach a job yet, so no GitHub App is made")


def opened(settings: Mapping[str, object]) -> GitHub:
    """The GitHub App's API for settings, as a mint opens it (github_app.api)."""
    return github_app.api(settings, os.environ)


def _now() -> int:
    return int(time.time())


@dataclass(frozen=True)
class Asked:
    """A start's arguments: the SHA-256 of the state the asking computer keeps, the port GitHub's redirect comes back
    to on its loopback, and whether the App replaces one kept."""

    digest: str
    port: int
    replace: bool


@dataclass(frozen=True)
class Start:
    """The start's work: the fleet's settings GitHub's addresses are read from, the client of the App's API for them,
    and the clock the start is kept by."""

    settings: Settings = unsettled
    client: Client = opened
    clock: Callable[[], int] = _now

    async def __call__(self, ctx: Context) -> str:
        given = asked(ctx.arguments)
        settings = await self.settings(ctx)
        web, hub = usable(settings, self.client)
        with hub:
            if await kept(ctx) and not given.replace:
                raise github.Failed(KEPT)
        left = f"{given.digest} {self.clock()} {int(given.replace)}"
        await ctx.put(store.GITHUB_APP_STARTED, Secret(left))
        form = f"{web}/settings/apps/new"
        back = f"http://{LOOPBACK}:{given.port}{BACK}"
        said = manifest(web, back, f"agent-warehouse-{secrets.token_hex(3)}")
        words = STARTED.format(form=form, complete=names.COMPLETE_GITHUB_APP, minutes=FRESH // 60)
        ctx.emit(EVENT, github.CONTROLLER, words, form=form, manifest=said, state="started")
        return "succeeded"


@dataclass(frozen=True)
class Complete:
    """The complete's work: the settings and client as the start's, the clock the start's age is read by, and how long
    the asking computer has to hand the state with the code (TAKE), looked for from step seconds."""

    settings: Settings = unsettled
    client: Client = opened
    clock: Callable[[], int] = _now
    take: float = TAKE
    step: float = STEP

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        if ctx.arguments:
            raise github.Failed(UNARGUED)
        settings = await self.settings(ctx)
        web, hub = usable(settings, self.client, LEFT)
        with hub:
            given = await apikey.taken(ctx, HANDED, self.take, self.step)
            if ctx.stopping.is_set():
                return "cancelled"
            state, _, code = ("" if given is None else given.reveal()).partition(":")
            if not state or not code:
                raise github.Failed(UNHANDED.format(seconds=round(self.take), web=web))
            replace = await self.spent(ctx, ctx.hold(state), web)
            app = await kept(ctx)
            if app and not replace:
                raise github.Failed(KEPT_SINCE.format(web=web))
            with ctx.shielded():
                try:
                    made = await asyncio.to_thread(self.converted, hub, ctx.hold(code), web)
                    await kept_as(ctx, made, web, app)
                except github.Failed:
                    raise
                except Exception as error:
                    raise github.Failed(UNCONVERTED.format(why=type(error).__name__, web=web)) from None
        install = f"{web}/apps/{made.slug}/installations/new"
        named = settings.get("github_username")
        user = named if isinstance(named, str) and named else None
        account = made.owner or user
        where = f"{account}'s account" if account else "the account GitHub made it under"
        said = MADE.format(slug=made.slug, install=install, where=where)
        if made.owner and user and made.owner.lower() != user.lower():
            said += ELSEWHERE.format(owner=made.owner, user=user)
        ctx.emit(EVENT, github.CONTROLLER, said, slug=made.slug, install=install, state="made")
        return "succeeded"

    async def spent(self, ctx: Context, state: Secret, web: str) -> bool:
        """The last start, its state's digest state's and FRESH seconds old at most, spent in the key holder, so that
        no code completes it twice: whether it replaces an App kept. Failed, naming the App left at web, where there
        is none, another, a stale one, or the spend is refused."""
        try:
            left = (await ctx.secret(store.GITHUB_APP_STARTED)).reveal()
        except Answered as refused:
            if refused.code == "secret.unset":
                raise github.Failed(NO_START.format(web=web)) from None
            raise
        found = _STARTED.fullmatch(left)
        if found is None:
            raise github.Failed(NO_START.format(web=web))
        digest = hashlib.sha256(state.reveal().encode()).hexdigest()
        if not hmac.compare_digest(digest, found[1]):
            raise github.Failed(ANOTHER.format(web=web))
        if self.clock() - int(found[2]) > FRESH:
            raise github.Failed(STALE.format(minutes=FRESH // 60, web=web))
        try:
            await ctx.put(store.GITHUB_APP_STARTED, Secret(store.SPENT))
        except Exception:
            raise github.Failed(UNSPENT.format(web=web)) from None
        return found[3] == "1"

    def converted(self, hub: GitHub, code: Secret, web: str) -> Made:
        """The App GitHub's API made of code, asked within CONVERT seconds; Failed in this kind's words, which never
        say the code."""
        from claude_vm.vendors.github import GitHubError, Refused
        from claude_vm.vendors.transport import TransportError

        try:
            return hub.converted(code, deadline=CONVERT)
        except Refused as refused:
            raise github.Failed(REFUSED.format(status=refused.status, web=web)) from None
        except (GitHubError, TransportError, ValueError) as error:
            raise github.Failed(UNCONVERTED.format(why=error, web=web)) from None


async def kept_as(ctx: Context, made: Made, web: str, over: bool) -> None:
    """The App's key, then its ID, put in the key holder, over an App kept where over; Failed, naming what to delete
    at GitHub, where either fails."""
    key = ctx.hold(made.key.reveal())
    try:
        await ctx.put(store.GITHUB_APP_KEY, key)
    except Exception:
        again = AGAIN if over else ""
        raise github.Failed(UNKEPT.format(slug=made.slug, web=web, again=again)) from None
    try:
        await ctx.put(store.GITHUB_APP_ID, Secret(str(made.id)))
    except Exception:
        unkept = UNREPLACED_ID if over else UNKEPT_ID
        raise github.Failed(unkept.format(slug=made.slug, web=web)) from None


def usable(settings: Mapping[str, object], client: Client, after: str = UNSTARTED) -> tuple[str, GitHub]:
    """GitHub's web address for the settings' API, and the client of that API opened; Failed where it cannot be, after
    said of the App's making (formatted with the web address)."""
    api = str(settings.get("github_app_api_url") or github_app.API)
    web = website(api)
    try:
        return web, client(settings)
    except github.Failed as failed:
        raise github.Failed(str(failed) + after.format(web=web)) from None
    except Exception as error:
        raise github.Failed(UNUSABLE.format(api=api, why=error) + after.format(web=web)) from None


async def kept(ctx: Context) -> bool:
    """Whether the key holder keeps an App's ID."""
    try:
        await ctx.secret(store.GITHUB_APP_ID)
    except Answered as refused:
        if refused.code == "secret.unset":
            return False
        raise
    return True


def asked(arguments: Mapping[str, object]) -> Asked:
    """A start's arguments as Asked; Failed for any other."""
    digest, port, replace = arguments.get(DIGEST), arguments.get(PORT), arguments.get(REPLACE, False)
    if (
        not set(arguments) <= {DIGEST, PORT, REPLACE}
        or not isinstance(digest, str)
        or not DIGESTED.fullmatch(digest)
        or not isinstance(port, int)
        or isinstance(port, bool)
        or not 1 <= port <= 65535
        or not isinstance(replace, bool)
    ):
        raise github.Failed(ARGUMENTS)
    return Asked(digest, port, replace)


def handed(state: str, code: str) -> Secret:
    """The complete's one input: the asking computer's state and GitHub's code together, so that no code is taken but
    with its state."""
    return Secret(f"{state}:{code}")


def website(api: str) -> str:
    """GitHub's web address for its API at api: github.com's for api.github.com's, an Enterprise server's own for its
    /api/v3, else the API's own address; Failed for one that is not https:// with a host and nothing after its path."""
    parts = urllib.parse.urlsplit(api.rstrip("/"))
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.query or parts.fragment:
        raise github.Failed("github_app_api_url is no https:// address of GitHub's API")
    if parts.netloc == GITHUB_API and not parts.path:
        return GITHUB_WEB
    return urllib.parse.urlunsplit(("https", parts.netloc, parts.path.removesuffix(ENTERPRISE_API), "", ""))


def manifest(web: str, back: str, name: str) -> str:
    """The App's manifest as GitHub takes it (X15): named name, private, its webhook off, contents to write and
    metadata to read, and GitHub's redirect to back."""
    return json.dumps(
        {
            "name": name,
            "url": web,
            "hook_attributes": {"url": HOOK, "active": False},
            "redirect_url": back,
            "public": False,
            "default_permissions": dict(PERMISSIONS),
            "default_events": [],
        },
        separators=(",", ":"),
    )


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant each of the two jobs is opened with (starter.Grants): its kind, for the controller."""
    if method in (names.MAKE_GITHUB_APP, names.COMPLETE_GITHUB_APP):
        return method, github.CONTROLLER
    return None


start: Final = Start()
complete: Final = Complete()
