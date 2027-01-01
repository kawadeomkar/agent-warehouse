"""The shell every screen but the bare pages is drawn in: what of a request it shows, built once per request by
app.render, the view a device chose (its view cookie, read strictly, holding no identity), the read of a
method the shell shows a count of, and the icons its sprite holds, each named by the one maker of its fragment
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final, Literal, TypeIs

from claude_vm.control.service import api
from claude_vm.control.service.page import session

Nav = Literal[
    "fleet", "inbox", "new", "runs", "settings", "hosts", "credentials", "control", "setup", "operations", "search"
]
Commands = Literal["off", "on"]
Theme = Literal["auto", "light", "dark"]
ICONS: Final = frozenset(
    {
        "fleet",
        "inbox",
        "new",
        "runs",
        "settings",
        "hosts",
        "credentials",
        "control",
        "setup",
        "operations",
        "more",
        "search",
    }
)
COMMANDS: Final[tuple[Commands, ...]] = ("off", "on")
THEMES: Final[tuple[Theme, ...]] = ("auto", "light", "dark")
VIEW: Final = f"{session.COOKIE}-view"
VIEW_LIFE: Final = 365 * 86400
WARN: Final = 15 * 60
BADGE_MOST: Final = 99
BACK: Final = re.compile(r"/[A-Za-z0-9._~/-]*(?:\?[A-Za-z0-9._~%=&+/:,@-]*)?")


@dataclass(frozen=True)
class View:
    """A device's view of the shell: whether commands are shown, and the theme, auto following the system's."""

    commands: Commands = "off"
    theme: Theme = "auto"

    @property
    def value(self) -> str:
        """The cookie's value of this view: the two fields, a dot between."""
        return f"{self.commands}.{self.theme}"


VIEWS: Final = {made.value: made for made in (View(one, other) for one in COMMANDS for other in THEMES)}


@dataclass(frozen=True)
class Shell:
    """The shell of one screen: its nav item, the session's device, the view, the path the view's forms go back to,
    the session's minutes left and whether the footer warns (None, False: not known), the jobs running that a device
    asked for (None: may not be read), the fleet's hosts where two or more, the one ?host= names ("": every host), and
    the Inbox's count where read, whether capped, and the seconds between the page's reads (0: unread, never again)."""

    active: Nav
    device: str
    commands: bool
    theme: Theme
    back: str
    left: int | None
    warn: bool
    running: int | None
    hosts: tuple[str, ...] = ()
    scope: str = ""
    inbox: int = 0
    capped: bool = False
    poll: float = 0

    @property
    def badge(self) -> str:
        """The Inbox's badge: its count, "N+" where capped, "99+" past BADGE_MOST; "" at 0."""
        if self.inbox > BADGE_MOST:
            return f"{BADGE_MOST}+"
        return f"{self.inbox}+" if self.inbox and self.capped else str(self.inbox or "")

    @property
    def needs(self) -> str:
        """The fleet's heading over what needs the person: the Inbox's count in words; "" where none is read."""
        return needing(self.inbox, self.capped) if self.inbox else ""


def view(value: str | None) -> View:
    """The view a cookie's value names, where it is one of VIEWS' whole; the default view for any other value."""
    return VIEWS.get(value, View()) if value is not None else View()


def sent(header: str | None) -> str | None:
    """The value of VIEW's one pair in a request's Cookie header as it came, never unquoted or unescaped; None where
    the header names it not once."""
    pairs = (pair.strip().partition("=") for pair in (header or "").split(";"))
    values = [value for name, _, value in pairs if name == VIEW]
    return values[0] if len(values) == 1 else None


def chosen(commands: str, theme: str) -> View | None:
    """The view a form's two fields choose, each one of its closed set; None otherwise."""
    return VIEWS.get(f"{commands}.{theme}") if commands in COMMANDS and theme in THEMES else None


def switched(fields: Mapping[str, str]) -> tuple[str, ...]:
    """The fields a view's form posts: its one switch's, cmd or theme, and back, so that the other is kept as the
    cookie holds it, whatever another page of the device's drew."""
    return ("cmd", "back") if "cmd" in fields else ("theme", "back")


def view_cookie(chose: View) -> str:
    """The Set-Cookie value that keeps chose in the browser for a year."""
    return f"{VIEW}={chose.value}; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age={VIEW_LIFE}"


def back(given: str, routed: Callable[[str], bool]) -> str:
    """given where it is a path of the page's own, of BACK's characters with no dot segment, that routed says the
    application serves; / otherwise, so that no form sends a browser anywhere else."""
    if BACK.fullmatch(given) is None or given.startswith("//"):
        return "/"
    path = given.partition("?")[0]
    return given if not {".", ".."} & set(path.split("/")) and routed(path) else "/"


def left(expires_at: int | None, now: float) -> tuple[int | None, bool]:
    """The whole minutes a session expiring at expires_at has left at now, and whether that is under WARN."""
    if expires_at is None:
        return None, False
    seconds = max(0, int(expires_at - now))
    return seconds // 60, seconds < WARN


def may(caller: api.Caller, method: str) -> bool:
    """Whether caller may ask method now: admitted to it and, where a review is owed, within that review (§16.11)."""
    return method in caller.methods and (caller.review is None or method in caller.review)


async def read(served: api.Api, caller: api.Caller, method: str) -> Mapping[str, object]:
    """method's answer as dispatch gives it to caller, or, where a review owed holds caller from it, the review's
    error, unasked, so that no refusal is written (§16.11)."""
    if caller.review is not None and method not in caller.review:
        return {"error": served.error(api.REVIEW)}
    return await served.dispatch(api.Request(method, {}), caller)


async def counted(served: api.Api, caller: api.Caller | None, method: str) -> int | None:
    """How many jobs method's answer lists that a device asked for, a person's or an agent's, as shell.js counts them,
    asked only where caller may ask it now; None where it may not, 0 where the answer is an error or lists none."""
    if caller is None or not may(caller, method):
        return None
    answer = (await read(served, caller, method)).get("result")
    listed = answer.get("jobs") if isinstance(answer, Mapping) else None
    found = listed if isinstance(listed, list) else []
    return sum(isinstance(one, Mapping) and bool(one.get("device")) for one in found)


async def tallied(served: api.Api, caller: api.Caller | None, method: str) -> tuple[int, bool]:
    """The total of the counts of method's answer and whether it says capped, read as read does and only where caller
    is admitted to method; (0, False) where it is not, or the answer is an error or counts no whole number."""
    if caller is None or method not in caller.methods:
        return 0, False
    return totalled(await read(served, caller, method))


def totalled(answer: Mapping[str, object]) -> tuple[int, bool]:
    """What needs the person in an answer of inbox.read's shape, counts.total but its setup tasks, and whether it says
    capped; (0, False) where it is an error or either count is no whole number."""
    result = answer.get("result")
    counts = result.get("counts") if isinstance(result, Mapping) else None
    total, setup = (counts.get("total"), counts.get("setup", 0)) if isinstance(counts, Mapping) else (None, None)
    if not isinstance(result, Mapping) or not _whole(total) or not _whole(setup):
        return 0, False
    return max(0, total - setup), result.get("capped") is True


def _whole(value: object) -> TypeIs[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def needing(count: int, capped: bool) -> str:
    """How many things need the person, in words, as the fleet's heading and the Inbox's line say it: the number the
    badge draws, with + where capped; shell.js says the heading's by the same rule."""
    if capped:
        return f"{count}+ things need you"
    return f"{count} {'thing needs' if count == 1 else 'things need'} you"


def icon_href(name: object) -> str:
    """The sprite's fragment of an icon, #i-<name>, for a name of ICONS; refused with ValueError otherwise."""
    if not isinstance(name, str) or name not in ICONS:
        raise ValueError("an icon is named by one of the sprite's")
    return f"#i-{name}"
