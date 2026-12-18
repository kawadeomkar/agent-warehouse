"""The page's session: a random token in a `__Host-` cookie, stored by its SHA-256 in the service's store with its
device, the tailnet node it was made from and its expiry, twelve hours on (docs/architecture/engine/11-control.md
§16.11)."""

from __future__ import annotations

import functools
import hashlib
import re
import secrets
import sqlite3
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from claude_vm.control.service.store import Store

COOKIE: Final = "__Host-aw"
LIFE: Final = 12 * 3600
TOKEN: Final = re.compile(r"[A-Za-z0-9_-]{43}")


def _now() -> int:
    return int(time.time())


def digest(token: str) -> bytes | None:
    """The stored digest of a cookie's token; None for a token not of its form."""
    return hashlib.sha256(token.encode()).digest() if TOKEN.fullmatch(token) else None


def cookie(token: str) -> str:
    """The Set-Cookie value that hands the browser token."""
    return f"{COOKIE}={token}; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age={LIFE}"


def ended() -> str:
    """The Set-Cookie value that takes the session's cookie out of the browser."""
    return f"{COOKIE}=; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"


async def opened(store: Store, device: str, node: str, clock: Callable[[], int] = _now) -> str | None:
    """A new session of device from node, stored: its token, for the cookie; None where device is no device of that
    node not revoked."""
    return await store.write(functools.partial(within, device, node, clock()))


def within(device: str, node: str, now: int, connection: sqlite3.Connection) -> str | None:
    """opened's session made in the transaction connection is in, at now."""
    token = secrets.token_urlsafe(32)
    return token if _open(hashlib.sha256(token.encode()).digest(), device, node, now, connection) else None


async def closed(store: Store, token: str) -> None:
    """The session of token removed from the store, where there is one."""
    held = digest(token)
    if held is not None:
        await store.write(functools.partial(_close, held))


def _open(held: bytes, device: str, node: str, now: int, connection: sqlite3.Connection) -> bool:
    row = connection.execute(
        "SELECT id FROM devices WHERE name = ? AND node = ? AND revoked_at IS NULL", (device, node)
    ).fetchone()
    if row is not None:
        connection.execute(
            "INSERT INTO sessions (digest, device, node, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (held, row[0], node, now, now + LIFE),
        )
    return row is not None


def _close(held: bytes, connection: sqlite3.Connection) -> None:
    connection.execute("DELETE FROM sessions WHERE digest = ?", (held,))
