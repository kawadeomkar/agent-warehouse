"""The kind names.LIST_GITHUB: the repositories of github_username, the account a deploy clones from, listed for the
page's New VM form by name alone, with the controller's GitHub login, else github_token, else no token (the public
ones), a token GitHub refuses passed for the next; one event of the names, whether a token was used, how many fit
before the cap, and which token by its state, never a token, an address or an owner
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import os
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from claude_vm.control import names
from claude_vm.control.job import github
from claude_vm.control.job.github_app import NAME
from claude_vm.control.keys import store
from claude_vm.control.service import jobs
from claude_vm.control.service.api import Refused as Answered
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.secret import Secret
    from claude_vm.vendors.github import Listing

API: Final = "https://api.github.com"
TARGET: Final = "controller"
EVENT: Final = names.LIST_GITHUB
STAGE: Final = "list"
MOST: Final = 1000
DOT: Final = "."
LOGIN: Final = "login"
TOKEN: Final = "token"
PUBLIC: Final = "none"
TOKENS: Final = ((LOGIN, store.GITHUB_ACCESS), (TOKEN, "github_token"))
INCLUDES: Final = ("github_projects_include_forks", "github_projects_include_archived")
UNNAMED: Final = "No repositories were listed: github_username names no GitHub account for a deploy to clone from"
UNLISTED: Final = "GitHub's repositories were not listed ({state}): {why}"
UNREACHED: Final = "GitHub's API at {url} is not reached from the controller: {why}"
PLAN: Final = jobs.Plan(lambda arguments: {}, lambda arguments: [STAGE])


class Client(Protocol):
    """GitHub's API as the listing and the login's check ask it (vendors/github.py's GitHub)."""

    def account(self, token: Secret) -> object: ...

    def repositories(
        self, name: str, token: Secret | None = None, include_forks: bool = False, include_archived: bool = False
    ) -> Listing: ...

    def close(self) -> None: ...


Opened = Callable[[Mapping[str, object]], Client]


def opened(settings: Mapping[str, object]) -> Client:
    """GitHub's API at github_projects_api_url, the address a VM lists its repositories at, through the proxy
    network_proxy chooses for it, verified against the certificates and tls_ca_file's file."""
    from claude_vm.vendors import proxy
    from claude_vm.vendors.github import GitHub

    url = _url(settings)
    tls_ca_file = settings.get("tls_ca_file") or None
    try:
        chosen = proxy.choose(str(settings.get("network_proxy") or proxy.ENVIRONMENT), os.environ, url)
        return GitHub(url, tls_ca_file=str(tls_ca_file) if tls_ca_file else None, proxy=chosen)
    except ValueError as error:
        raise github.Failed(UNREACHED.format(url=url, why=error)) from None


def kept(listed: Iterable[str], exclude: Collection[str]) -> tuple[tuple[str, ...], int]:
    """The names of listed the form may offer, in their order: each of NAME's form with no leading dot (. and .. among
    them, which a VM never clones), none of exclude, the first MOST of them; and how many fit before that cap."""
    fit = [name for name in listed if NAME.fullmatch(name) and not name.startswith(DOT) and name not in exclude]
    return tuple(fit[:MOST]), len(fit)


def said(event: Mapping[str, object]) -> tuple[str, ...] | None:
    """The names an event of EVENT holds, where each is one kept would keep and there are at most MOST; else None."""
    data = event.get("data")
    found = data.get("names") if isinstance(data, Mapping) and event.get("kind") == EVENT else None
    if not isinstance(found, list) or not all(isinstance(name, str) for name in found):
        return None
    names_of = tuple(str(name) for name in found)
    return names_of if kept(names_of, ())[0] == names_of else None


@dataclass(frozen=True)
class Lister:
    """The kind's work: GitHub's API opened for the fleet's settings (client), asked off the event loop."""

    client: Opened = opened

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        settings = ctx.settings()
        username, exclude = _username(settings), _excluded(settings)
        if not username:
            raise github.Failed(UNNAMED)
        forks, archived = (settings.get(each) is True for each in INCLUDES)
        refused: list[str] = []

        async def listed(state: str, token: Secret | None) -> str:
            listing = await asyncio.to_thread(_listed, self.client, settings, state, username, token, (forks, archived))
            shown, fit = kept((repository.name for repository in listing.repositories), exclude)
            data = {"names": list(shown), "private": token is not None, "listed": fit, "used": state}
            ctx.emit(EVENT, None, f"{len(shown)} repositories listed.", **data, refused=refused)
            return "succeeded"

        for state, name in TOKENS:
            token = None if state == LOGIN and _url(settings) != API else await _kept(ctx, name)
            if token is None:
                continue
            try:
                return await listed(state, token)
            except _Denied:
                refused.append(state)
        return await listed(PUBLIC, None)


class _Denied(Exception):
    """GitHub did not take the token (vendors/github.py's Denied)."""


def _url(settings: Mapping[str, object]) -> str:
    return str(settings.get("github_projects_api_url") or API).rstrip("/")


def _username(settings: Mapping[str, object]) -> str:
    found = settings.get("github_username") or ""
    if not isinstance(found, str):
        raise github.Failed("github_username is a GitHub account's name")
    return found


def _excluded(settings: Mapping[str, object]) -> frozenset[str]:
    found = settings.get("github_projects_exclude") or ()
    if isinstance(found, str) or not isinstance(found, Iterable) or not all(isinstance(one, str) for one in found):
        raise github.Failed("github_projects_exclude is a list of repository names")
    return frozenset(found)


async def _kept(ctx: Context, name: str) -> Secret | None:
    try:
        return await ctx.secret(name)
    except Answered as refused:
        if refused.code == "secret.unset":
            return None
        raise


def _listed(
    opening: Opened,
    settings: Mapping[str, object],
    state: str,
    username: str,
    token: Secret | None,
    including: tuple[bool, bool],
) -> Listing:
    """username's listing, the account a deploy clones from, with token (its private repositories where the token is
    that account's own); _Denied where GitHub did not take token, Failed in one line for any other failure."""
    from claude_vm.vendors.github import Denied, GitHubError
    from claude_vm.vendors.transport import TransportError

    hub = opening(settings)
    try:
        return hub.repositories(username, token, include_forks=including[0], include_archived=including[1])
    except Denied:
        raise _Denied from None
    except (GitHubError, TransportError, ValueError) as error:
        raise github.Failed(UNLISTED.format(state=state, why=one_line(str(error), None))) from None
    finally:
        hub.close()


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant the job is opened with (starter.Grants): its kind, for the controller."""
    return (names.LIST_GITHUB, TARGET) if method == names.LIST_GITHUB else None


work: Final = Lister()
