"""The guard: plain ASGI middleware that admits a request only from a tailnet node, named by `tailscale whois --json`
for the address Serve forwards, whose stable ID is a device's, or, for a node no device holds, to a one-time link's own
path while that link is live and unused; it gives every response the policy headers, and has each refusal audited, once
a minute for each reason and node (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import ipaddress
import json
import re
import time
from collections.abc import Awaitable, Callable, MutableMapping, Sequence
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    import asyncio

FORWARDED_FOR: Final = b"x-forwarded-for"
FORWARDED_HOST: Final = b"x-forwarded-host"
TAGGED: Final = "tagged-devices"
NOT_FOUND: Final = b"peer not found"
STABLE_ID: Final = re.compile(r"[A-Za-z0-9_-]{1,64}")
JOIN_PATH: Final = re.compile(r"/join/([0-9a-f]{32})/(?:page\.css|ceremony\.js|open)?")
LIFE: Final = 60.0
WAIT: Final = 5.0
SAID_MOST: Final = 1 << 16
NODE: Final = "aw.node"
DEVICE: Final = "aw.device"
POLICY: Final = (
    (
        b"content-security-policy",
        b"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
        b"manifest-src 'self'; worker-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'; "
        b"require-trusted-types-for 'script'; trusted-types page-worker",
    ),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"publickey-credentials-get=(self), publickey-credentials-create=(self)"),
    (b"cache-control", b"no-store"),
)
REFUSED: Final = b"Not admitted.\n"
GUARDED: Final = "page"
HOST: Final = "page.host"
UNNAMED: Final = "page.node"
STRANGER: Final = "page.device"
SAID_EVERY: Final = 60.0
KEPT_MOST: Final = 1024

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
App = Callable[[Scope, Receive, Send], Awaitable[None]]
Device = Callable[[str], Awaitable[str | None]]
Refusal = Callable[[str, str | None], Awaitable[None]]
Joining = Callable[[str], Awaitable[bool]]


def node_of(said: bytes) -> str | None:
    """The stable ID of the node `whois --json` said, None where it is a tagged node, has no user's identity, or
    the answer is not of its shape."""
    answered = _answer(said)
    return None if answered is None else answered[0]


def heard(code: int, said: bytes, err: bytes) -> tuple[str | None] | None:
    """What whois's exit and output clearly say, to be kept: a node's stable ID or (None,) for no person's node, the
    peer not found among them; None for any other failure, asked again at the next request."""
    if code == 1 and NOT_FOUND in err:
        return (None,)
    return _answer(said) if code == 0 else None


def _answer(said: bytes) -> tuple[str | None] | None:
    try:
        answer = json.loads(said)
    except ValueError:
        return None
    node = answer.get("Node") if isinstance(answer, dict) else None
    profile = answer.get("UserProfile") if isinstance(answer, dict) else None
    if not isinstance(node, dict) or not isinstance(profile, dict):
        return None
    stable, tags, login = node.get("StableID"), node.get("Tags"), profile.get("LoginName")
    if tags or not isinstance(login, str) or not login or login == TAGGED:
        return (None,)
    return (stable,) if isinstance(stable, str) and STABLE_ID.fullmatch(stable) else (None,)


def own(said: bytes) -> str:
    """Why `tailscale status --json`'s answer said is no person's node of the computer's own (card L18f): not Running,
    tagged, or its user no login of a person's (TAGGED); "" where it is one."""
    try:
        answer = json.loads(said)
    except ValueError:
        return "said no status this program reads"
    answer = answer if isinstance(answer, dict) else {}
    state, me, users = answer.get("BackendState"), answer.get("Self"), answer.get("User")
    if state != "Running":
        return f"is not running ({state if isinstance(state, str) and STABLE_ID.fullmatch(state) else 'no state'})"
    me = me if isinstance(me, dict) else {}
    if me.get("Tags"):
        return "joined the tailnet by a tagged key, so its node is the tag's"
    user = users.get(str(me.get("UserID"))) if isinstance(users, dict) else None
    login = user.get("LoginName") if isinstance(user, dict) else None
    if not isinstance(login, str) or not login or login == TAGGED:
        return "names no person's login for its node"
    return ""


class Whois:
    """The node an address of the tailnet is, by program's `whois --json` run as a child within wait seconds, each
    clear answer kept life seconds by clock; any other is asked again at the next request."""

    def __init__(
        self,
        program: Sequence[str] = ("tailscale",),
        life: float = LIFE,
        wait: float = WAIT,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.program = tuple(program)
        self.life = life
        self.wait = wait
        self.clock = clock
        self._kept: dict[str, tuple[float, str | None]] = {}

    async def __call__(self, address: str) -> str | None:
        """The stable ID of the node at address, or None where it is no node a person's identity is."""
        now = self.clock()
        self._kept = {key: kept for key, kept in self._kept.items() if now - kept[0] < self.life}
        if address in self._kept:
            return self._kept[address][1]
        said = await self._asked(address)
        if said is None:
            return None
        self._kept[address] = (now, said[0])
        return said[0]

    async def _asked(self, address: str) -> tuple[str | None] | None:
        import asyncio
        import subprocess

        try:
            child = await asyncio.create_subprocess_exec(
                *self.program,
                "whois",
                "--json",
                address,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError:
            return None
        try:
            async with asyncio.timeout(self.wait):
                said, err = await asyncio.gather(_read(child, child.stdout), _read(child, child.stderr))
                code = await child.wait()
        except TimeoutError:
            child.kill()
            await child.wait()
            return None
        return heard(code, said, err) if len(said) <= SAID_MOST and len(err) <= SAID_MOST else None


async def _read(child: asyncio.subprocess.Process, stream: asyncio.StreamReader | None) -> bytes:
    said = b""
    while stream is not None and len(said) <= SAID_MOST:
        chunk = await stream.read(SAID_MOST + 1 - len(said))
        if not chunk:
            break
        said += chunk
    if len(said) > SAID_MOST:
        child.kill()
    return said


def _one(scope: Scope, name: bytes) -> str | None:
    given = [value for key, value in scope.get("headers", ()) if key == name]
    if len(given) != 1:
        return None
    try:
        return given[0].decode("ascii")
    except UnicodeDecodeError:
        return None


def _address(said: str | None) -> str | None:
    try:
        return None if said is None else str(ipaddress.ip_address(said))
    except ValueError:
        return None


class Guard:
    """app behind the guard: a request admitted only where Serve forwarded it for host name, from an address whois
    names a node of, whose stable ID device names a device of, or no device but a path of JOIN_PATH whose link
    joining says is live, with the node and device (None) in its scope's state; every response given the policy
    headers, a refusal 403 and given to refused, its reason and node, at most once each SAID_EVERY seconds of clock."""

    def __init__(
        self,
        app: App,
        name: str,
        whois: Callable[[str], Awaitable[str | None]],
        device: Device,
        refused: Refusal | None = None,
        clock: Callable[[], float] = time.monotonic,
        joining: Joining | None = None,
    ) -> None:
        self.app = app
        self.name = name
        self.whois = whois
        self.device = device
        self.refused = refused
        self.clock = clock
        self.joining = joining
        self._said: dict[tuple[str, str | None], float] = {}

    async def _refused(self, why: str, node: str | None) -> None:
        now = self.clock()
        self._said = {key: at for key, at in self._said.items() if now - at < SAID_EVERY}
        if self.refused is None or (why, node) in self._said or len(self._said) >= KEPT_MOST:
            return
        self._said[why, node] = now
        await self.refused(why, node)

    async def _joins(self, scope: Scope) -> bool:
        path = JOIN_PATH.fullmatch(str(scope.get("path", "")))
        return self.joining is not None and path is not None and await self.joining(path.group(1))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return

        async def sent(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                kept = [(key, value) for key, value in message.get("headers", ()) if key not in dict(POLICY)]
                message = {**message, "headers": [*kept, *POLICY]}
            await send(message)

        address = _address(_one(scope, FORWARDED_FOR))
        node = None
        if address is not None and _one(scope, FORWARDED_HOST) == self.name:
            node = await self.whois(address)
        device = None if node is None else await self.device(node)
        if node is not None and device is None and await self._joins(scope):
            state = scope.setdefault("state", {})
            state[NODE], state[DEVICE] = node, None
            await self.app(scope, receive, sent)
            return
        if node is None or device is None:
            await sent({"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain")]})
            await sent({"type": "http.response.body", "body": REFUSED})
            unasked = address is None or _one(scope, FORWARDED_HOST) != self.name
            await self._refused(HOST if unasked else UNNAMED if node is None else STRANGER, node)
            return
        state = scope.setdefault("state", {})
        state[NODE], state[DEVICE] = node, device
        await self.app(scope, receive, sent)
