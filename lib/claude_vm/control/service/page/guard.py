"""The guard: plain ASGI middleware that admits a request only from a tailnet node, named by `tailscale whois --json`
for the address Serve forwards, whose stable ID is a device's, and gives every response the policy headers
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import ipaddress
import json
import re
import time
from collections.abc import Awaitable, Callable, MutableMapping, Sequence
from typing import Any, Final

FORWARDED_FOR: Final = b"x-forwarded-for"
FORWARDED_HOST: Final = b"x-forwarded-host"
TAGGED: Final = "tagged-devices"
STABLE_ID: Final = re.compile(r"[A-Za-z0-9_-]{1,64}")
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
        b"require-trusted-types-for 'script'; trusted-types 'none'",
    ),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"publickey-credentials-get=(self), publickey-credentials-create=(self)"),
    (b"cache-control", b"no-store"),
)
REFUSED: Final = b"Not admitted.\n"

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
App = Callable[[Scope, Receive, Send], Awaitable[None]]
Device = Callable[[str], Awaitable[str | None]]


def node_of(said: bytes) -> str | None:
    """The stable ID of the node `whois --json` said, None where it is a tagged node, has no user's identity, or
    the answer is not of its shape."""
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
        return None
    return stable if isinstance(stable, str) and STABLE_ID.fullmatch(stable) else None


class Whois:
    """The node an address of the tailnet is, by program's `whois --json` run as a child within wait seconds, each
    answer kept life seconds by clock; a child that fails to answer in time is asked again at the next request."""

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
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            return None
        said = b""
        try:
            async with asyncio.timeout(self.wait):
                while child.stdout is not None and len(said) <= SAID_MOST:
                    chunk = await child.stdout.read(SAID_MOST + 1 - len(said))
                    if not chunk:
                        break
                    said += chunk
                if len(said) > SAID_MOST:
                    child.kill()
                code = await child.wait()
        except TimeoutError:
            child.kill()
            await child.wait()
            return None
        if code == 1:
            return (None,)
        return (node_of(said),) if code == 0 and len(said) <= SAID_MOST else None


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
    names a node of, whose stable ID device names a device of, with the node and device in its scope's state; every
    response given the policy headers, a refusal 403."""

    def __init__(self, app: App, name: str, whois: Callable[[str], Awaitable[str | None]], device: Device) -> None:
        self.app = app
        self.name = name
        self.whois = whois
        self.device = device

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
        if node is None or device is None:
            await sent({"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain")]})
            await sent({"type": "http.response.body", "body": REFUSED})
            return
        state = scope.setdefault("state", {})
        state[NODE], state[DEVICE] = node, device
        await self.app(scope, receive, sent)
