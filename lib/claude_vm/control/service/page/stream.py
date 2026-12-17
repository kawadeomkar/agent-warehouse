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
    import asyncio

    from claude_vm.control.service.jobs import Notice

HEARTBEAT: Final = 15.0
MOST: Final = 8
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


class Held:
    """One stream of job's held open: closed by its device's revoke or the service's stop."""

    def __init__(self, job: str = "") -> None:
        import asyncio

        self.job = job
        self.closed = asyncio.Event()

    def close(self) -> None:
        self.closed.set()

    def is_closing(self) -> bool:
        return self.closed.is_set()


class Streams:
    """The streams open, at most most a device: each ended by close, as the service's stop begins."""

    def __init__(self, most: int = MOST) -> None:
        self.most = most
        self._open: dict[str, set[Held]] = {}

    def open(self, device: str, job: str = "") -> Held | None:
        """A stream of device's held open, of job's; None where device holds most already."""
        held = self._open.setdefault(device, set())
        if len(held) >= self.most:
            return None
        made = Held(job)
        held.add(made)
        return made

    def left(self, device: str, held: Held) -> None:
        """held no longer open."""
        kept = self._open.get(device, set()) - {held}
        if kept:
            self._open[device] = kept
        else:
            self._open.pop(device, None)

    def held(self, device: str) -> int:
        """How many streams device holds open."""
        return len(self._open.get(device, ()))

    def watched(self, device: str, job: str) -> bool:
        """Whether device holds a stream of job's open: a page of its that shows the run."""
        return any(each.job == job for each in self._open.get(device, ()))

    def close(self) -> None:
        """Every stream open ended."""
        for held in self._open.values():
            for each in held:
                each.close()


async def frames(
    following: AsyncGenerator[Notice],
    state: Callable[[], Awaitable[str | None]],
    admitted: Callable[[], Awaitable[bool]],
    closed: asyncio.Event,
    heartbeat: float = HEARTBEAT,
) -> AsyncGenerator[bytes]:
    """The stream: the retry, each notice following gives as its frame, a heartbeat after heartbeat seconds with
    none, and once following ends, the job's end with its state; ended with no end where closed is set or admitted,
    asked at the start and once each heartbeat, says no. following is closed however the stream ends."""
    import asyncio

    yield f"retry: {RETRY}\n\n".encode()
    loop = asyncio.get_running_loop()
    pending: asyncio.Future[Notice] = asyncio.ensure_future(anext(following))
    ending = asyncio.ensure_future(closed.wait())
    try:
        if not await admitted():
            return
        asked = loop.time()
        while True:
            done, _ = await asyncio.wait({pending, ending}, timeout=heartbeat, return_when=asyncio.FIRST_COMPLETED)
            if ending.done():
                return
            if not done or loop.time() - asked >= heartbeat:
                if not await admitted():
                    return
                asked = loop.time()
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
        ending.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await pending
        await following.aclose()
