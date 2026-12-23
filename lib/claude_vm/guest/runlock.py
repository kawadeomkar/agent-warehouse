"""The run lock on a machine, at the computer (card L20a, docs/architecture/engine/10-guest.md §16.10): `take` runs the
helper's run-hold as root over a session of its own and holds it for as long as the run keeps its `Lease`, a line sent
every lease/BEATS seconds; `Busy`, naming whose run holds the machine, where the take does not wait, and that run said
first where it waits; `lost` called where the session ends before the Lease is given up."""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
import json
import time
from collections.abc import AsyncGenerator, Callable, Mapping
from typing import TYPE_CHECKING, Final

from claude_vm.guest import bundle, remote
from claude_vm.ssh import runner

if TYPE_CHECKING:
    from claude_vm.runs.children import Process
    from claude_vm.runs.job import Job

PATH: Final = "/run/agent-warehouse/run.lock"
VERB: Final = "run-hold"
LEASE: Final = 30.0
BEATS: Final = 3
SECONDS: Final = 20.0
BAD_ANSWER: Final = "it answered as run-hold never does"
REFUSED: Final = "run-hold refused {path} ({error})"
WORD_MOST: Final = 128
SINCE_AHEAD: Final = 86400
NO_ANSWER: Final = "run-hold said nothing within {seconds:g} s"


@dataclasses.dataclass(frozen=True)
class Holder:
    """Whose run holds a machine's lock: its fleet's ID, its run's and when it took it (seconds since the epoch)."""

    fleet: str
    run: str
    since: int


@dataclasses.dataclass(frozen=True)
class Busy:
    """Another run holds the machine's lock, holder where its file names one."""

    holder: Holder | None


@dataclasses.dataclass(frozen=True)
class NotReached:
    """No lock taken: why, one sentence; asked, where sudo refused it for want of a password (remote.NotRun's)."""

    why: str
    asked: bool = False


def _word(word: object) -> bool:
    return isinstance(word, str) and 0 < len(word) <= WORD_MOST and word.isprintable()


def holder_of(named: object) -> Holder | None:
    """The Holder named names, held to run-hold's words (each word printable, 1 to WORD_MOST characters; since a whole
    number of seconds, none negative); None for anything else. A machine's clock ahead of this one's is no refusal: run
    -hold's own held line carries the machine's time (review 627's L1)."""
    if not isinstance(named, Mapping):
        return None
    fleet, run, since = named.get("fleet"), named.get("run"), named.get("since")
    if not (_word(fleet) and _word(run) and type(since) is int and since >= 0):
        return None
    assert isinstance(fleet, str) and isinstance(run, str)
    return Holder(fleet, run, since)


def whose(holder: Holder | None) -> str:
    """holder said as a sentence names it: fleet F's run R (since HH:MM:SS UTC), or another run; its time left out
    where it is more than SINCE_AHEAD past now, as a clock far ahead, or a year past 9999, would say it."""
    if holder is None:
        return "another run"
    named = f"fleet {holder.fleet}'s run {holder.run}"
    if holder.since > time.time() + SINCE_AHEAD:
        return named
    since = datetime.datetime.fromtimestamp(holder.since, datetime.UTC).strftime("%H:%M:%S")
    return f"{named} (since {since} UTC)"


class Lease:
    """A machine's run lock, held by a session of the run's own (runner.Held) while it is sent a line every
    lease/BEATS seconds; given up at release, or where the session ends first, lost(why) called once."""

    def __init__(
        self, session: runner.Held, holder: Holder, lease: float, lost: Callable[[str], None] | None = None
    ) -> None:
        import asyncio

        self.session = session
        self.holder = holder
        self.released = False
        self.ended = asyncio.Event()
        self._lost = lost
        self._beats = asyncio.ensure_future(self._beat(lease / BEATS))
        self._watch = asyncio.ensure_future(self._watched())

    async def _beat(self, every: float) -> None:
        import asyncio

        with contextlib.suppress(runner.Ended):
            while True:
                await asyncio.sleep(every)
                await self.session.send("")

    async def _watched(self) -> None:
        said = "its session ended"
        async for line in self.session.lines():
            with contextlib.suppress(ValueError):
                found = json.loads(line)
                if isinstance(found, dict) and found.get("ended") == "lease":
                    said = "its lease passed with no word from this run"
        self.ended.set()
        self._beats.cancel()
        if not self.released and self._lost is not None:
            self._lost(said)

    async def release(self) -> None:
        """The lock given up: its session's input closed, so run-hold ends and the lock is free."""
        import asyncio

        if self.released:
            return
        self.released = True
        self._beats.cancel()
        await self.session.close()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(self.ended.wait()), SECONDS)
        await self.session.end()


def _asked(fleet: str, run: str, lease: float, wait: bool, stand_in: tuple[str, int, int] | None) -> dict[str, object]:
    asked: dict[str, object] = {"fleet": fleet, "run": run, "lease": lease, "wait": wait}
    if stand_in is not None:
        root, uid, gid = stand_in
        asked |= {"root": root, "owner": [uid, gid]}
    return asked


def _why(outcome: remote.Outcome) -> str:
    if isinstance(outcome, remote.NotRun):
        return outcome.said or "the helper did not run"
    if isinstance(outcome, remote.NotAnswered):
        return outcome.why
    return BAD_ANSWER


async def take(
    job: Job,
    target: runner.Target,
    *,
    fleet: str,
    run: str,
    wait: bool,
    env: Mapping[str, str],
    password: remote.Password | None,
    said: Callable[[str], None] | None = None,
    lost: Callable[[str], None] | None = None,
    lease: float = LEASE,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    started: Callable[[Process], None] | None = None,
    stand_in: tuple[str, int, int] | None = None,
) -> Lease | Busy | NotReached:
    """target's run lock taken for fleet's run: a Lease; Busy naming whose run holds it where not wait, said(whose)
    where it waits; NotReached where run-hold did not take it, or said nothing within SECONDS of its start, or of its
    waiting's line where it waits. stand_in, a test's alone: the folder that stands for / and the owner's uid and gid.
    Its session ended wherever it gives no Lease, cancelled too."""
    import asyncio

    asked = _asked(fleet, run, lease, wait, stand_in)
    held = {"password": password, "env": env, "seconds": SECONDS, "python": python, "become_exe": become_exe}
    begun = await remote.held(job, target, VERB, asked=asked, started=started, **held)
    if not isinstance(begun, runner.Held):
        return NotReached(_why(begun), isinstance(begun, remote.NotRun) and begun.asked)
    lines = begun.lines()
    assert isinstance(lines, AsyncGenerator)
    forms = () if password is None else password.forms()
    waiting = False
    try:
        while True:
            try:
                line = await (anext(lines) if waiting else asyncio.wait_for(anext(lines), SECONDS))
            except StopAsyncIteration:
                break
            except TimeoutError:
                await begun.end()
                return NotReached(NO_ANSWER.format(seconds=SECONDS))
            try:
                found = json.loads(line)
            except ValueError:
                break
            if not isinstance(found, dict) or len(found) not in (1, 2):
                break
            if "waiting" in found and len(found) == 1 and not waiting:
                waiting = True
                if said is not None:
                    said(whose(holder_of(found["waiting"])))
                continue
            if "held" in found and len(found) == 1 and (mine := holder_of(found["held"])) is not None:
                await lines.aclose()
                return Lease(begun, mine, lease, lost)
            if found.get("error") == "held" and set(found) == {"error", "by"}:
                await begun.end()
                return Busy(holder_of(found["by"]))
            if isinstance(error := found.get("error"), str) and len(found) == 1:
                await begun.end()
                return NotReached(REFUSED.format(error=remote._one_line(error[:WORD_MOST]), path=PATH))
            break
    except BaseException:
        await begun.end()
        raise
    finally:
        await lines.aclose()
    await begun.end()
    result = await begun.result()
    error = result.said if isinstance(result, runner.Done) and result.said else BAD_ANSWER
    return NotReached(remote._one_line(error, forms))
