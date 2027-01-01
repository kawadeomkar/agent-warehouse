"""The renewal's check (names.RENEW_GITHUB with github.CHECK, Credentials' Test): GitHub asked, by one read of the
login's account with the login's own token, whether it still takes the controller's GitHub login; nothing kept,
renewed or cleared, no VM reached, the account never said, and a refusal a renewal kept said beside GitHub's answer
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final

from claude_vm.control.job import github, github_repos
from claude_vm.control.keys import store
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.secret import Secret

WORKS: Final = "GitHub takes the controller's GitHub login. Nothing was renewed, and no VM was sent anything."
UNASKED: Final = "GitHub did not say whether it still takes the controller's GitHub login: {why}"
TURNED: Final = f"GitHub does not take the controller's GitHub login. This check changed nothing: {github.AGAIN}"
ENDED: Final = "GitHub does not take the login's token, which ended at {ends}, and a check renews nothing: {next}"
NEXT: Final = "the next renewal, which runs every {minutes} minutes, asks GitHub for a new one"
UNRENEWED: Final = "github_auth is off, so nothing renews the login"
MARKED: Final = (
    f"GitHub {{takes}} the login's token now, but refused to renew the login before, so no renewal runs: {github.AGAIN}"
)
API_URL: Final = "github_projects_api_url"


@dataclass(frozen=True)
class Checker:
    """The check's work: GitHub's own API opened through the fleet's proxy and certificates (client), asked off the
    event loop, and the clock a token's end is read by."""

    client: github_repos.Opened = github_repos.opened
    clock: Callable[[], float] = time.time

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        held = await github._kept(ctx, store.GITHUB_LOGIN)
        if held is None:
            raise github.SignInAgain(github.UNKEPT)
        token, ends = github.asking(ctx, held)
        renewed = await github.auth_on(ctx)
        taken = await asyncio.to_thread(_taken, self.client, ctx.settings(), token)
        if await github.marked(ctx, held):
            raise github.NoLongerTaken(MARKED.format(takes="takes" if taken else "does not take"), ends)
        if not taken and datetime.fromisoformat(ends).timestamp() <= self.clock():
            after = NEXT.format(minutes=github.PERIOD // 60) if renewed else UNRENEWED
            raise github.Failed(ENDED.format(ends=ends, next=after))
        if not taken:
            raise github.NoLongerTaken(TURNED, ends)
        said = WORKS if renewed else f"{WORKS} But {UNRENEWED}."
        ctx.emit("signin", github.CONTROLLER, said, provider="github", state="works", expires=ends)
        return "succeeded"


def _taken(client: github_repos.Opened, settings: dict[str, object], token: Secret) -> bool:
    """Whether GitHub answers token with its account, False where it refuses it (a 401); Failed for any other
    answer or none. The login is github.com's, so no other API's address is asked."""
    from claude_vm.vendors.github import Denied, GitHubError
    from claude_vm.vendors.transport import TransportError

    hub = client({**settings, API_URL: github_repos.API})
    try:
        hub.account(token)
    except Denied:
        return False
    except (GitHubError, TransportError, ValueError) as error:
        raise github.Failed(UNASKED.format(why=one_line(str(error), None))) from None
    finally:
        hub.close()
    return True


work: Final = Checker()
