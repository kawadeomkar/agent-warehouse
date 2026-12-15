"""A job's events as server-sent events, written by hand: numbered frames from the follower in the service's process,
a heartbeat as a real event, and the cursor from the query or the browser's own header
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from claude_vm.control.service.jobs import Notice

HEARTBEAT: Final = 15.0
RETRY: Final = 3000
EVENT: Final = "event"
BEAT: Final = "hb"
END: Final = "end"
CURSOR: Final = re.compile(r"[0-9]{1,15}")


def cursor(after: str | None, last: str | None) -> int | None:
    """The sequence number to follow from: the browser's Last-Event-ID where it sent one, else the query's after, else
    0; None where the one taken is not a whole number."""
    given = last if last is not None else after
    if given is None:
        return 0
    return int(given) if CURSOR.fullmatch(given) else None


def frame(kind: str, data: Mapping[str, object], seq: int | None = None) -> bytes:
    """One event's frame: its number where it has one, its kind and its data as one line of JSON."""
    numbered = "" if seq is None else f"id: {seq}\n"
    return f"{numbered}event: {kind}\ndata: {json.dumps(dict(data), separators=(',', ':'))}\n\n".encode()


async def frames(
    following: AsyncGenerator[Notice], state: Callable[[], Awaitable[str | None]], heartbeat: float = HEARTBEAT
) -> AsyncGenerator[bytes]:
    """The stream: the retry, each notice following gives as its frame, a heartbeat after heartbeat seconds with
    none, and once following ends, the job's end with its state; following is closed however the stream ends."""
    import asyncio

    yield f"retry: {RETRY}\n\n".encode()
    pending: asyncio.Future[Notice] = asyncio.ensure_future(anext(following))
    try:
        while True:
            done, _ = await asyncio.wait({pending}, timeout=heartbeat)
            if not done:
                yield frame(BEAT, {})
                continue
            try:
                notice = pending.result()
            except StopAsyncIteration:
                break
            yield frame(EVENT, notice.event, notice.seq)
            pending = asyncio.ensure_future(anext(following))
        yield frame(END, {"state": await state()})
    finally:
        pending.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await pending
        await following.aclose()
