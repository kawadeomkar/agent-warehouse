"""control --retire's hold of the controller from the computer (card L25a, X76's B3, §16.11): retire.hold asked once
and answered at once; then retire.drained asked each step until no job the controller started is open, and asked again
at the deadline before deciding. Drained, the hold's digest of the store is the answer; else the jobs left are named,
each with the machines it locks, and the run stops with the hold standing, which the retire run again goes on from."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from typing import Final, Protocol

from claude_vm.control import retire
from claude_vm.control.service import retiring
from claude_vm.schema import printer
from claude_vm.text import one_line

STEP: Final = 5.0
MOST: Final = 1800.0
SHOWN_MOST: Final = 8
HELD: Final = "The controller {controller} is held for the retire, with no job of its open."
WAITING: Final = (
    "The controller {controller} is held for the retire; it waits for {count} job(s) it had started: {jobs}."
)
LEFT: Final = (
    "error: the controller {controller} is held for the retire, but {count} job(s) it had started still run after"
    " {seconds} s: {jobs}. Nothing of the record or the pool's mark was changed; {retire} run again goes on from the"
    " hold once they have ended"
)
UNHELD: Final = (
    "error: the controller {controller} did not hold for the retire ({why}): nothing of the record or the pool's mark"
    " was changed; {retire} run again asks it again"
)
STANDS: Final = (
    "error: the controller {controller} is held for the retire ({why}), and the hold stands: nothing of the record or"
    " the pool's mark was changed; {retire} run again goes on from the hold"
)
MAYBE: Final = (
    "error: the controller {controller} may be held for the retire ({why}), which this computer could not read again:"
    " nothing of the record or the pool's mark was changed; {retire} run again asks it again and goes on from the hold"
)
UNREAD: Final = "it answered in a form this aw does not read"
CANCELLED: Final = (
    "The controller {controller}, held for the retire, cancelled {count} Claude sign-in(s) waiting for a code, which a"
    " code given now would not complete: {machines}."
)
UNDIGESTED: Final = (retiring.UNDIGESTED, retiring.UNREAD)


class Session(Protocol):
    def call(self, method: str, params: Mapping[str, object]) -> object: ...


def held(
    session: Session,
    controller: str,
    *,
    say: Callable[[str], None],
    step: float = STEP,
    most: float = MOST,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    again: Callable[[], Session] | None = None,
) -> retire.Hold:
    """The controller held over session and drained (retire.hold, retire.drained each step seconds, most seconds at
    most, then retire.hold again): its Hold, the digest the last answer's. retire.Refused, exit 2, naming the jobs open
    at the deadline, or whether it holds (an answer lost read again once over again's new session); say is given each
    change of the jobs waited for, and the sign-ins each hold cancelled."""
    started = clock()
    answer, method = _asked(session, retiring.HOLD, controller, again), retiring.HOLD
    waited: tuple[str, ...] = ()
    while True:
        _cancelled(answer, controller, say)
        jobs = _jobs(answer)
        if not jobs and method == retiring.DRAINED:
            answer, method = _asked(session, retiring.HOLD, controller, again), retiring.HOLD
            continue
        if not jobs:
            return retire.Hold(HELD.format(controller=controller), str(answer["digest"]))
        if jobs != waited:
            waited = jobs
            say(WAITING.format(controller=controller, count=len(jobs), jobs=", ".join(jobs[:SHOWN_MOST])))
        if clock() - started >= most:
            answer, method = _asked(session, retiring.DRAINED, controller, again), retiring.DRAINED
            jobs = _jobs(answer)
            if jobs:
                named = {"controller": controller, "count": len(jobs), "seconds": int(most), "retire": retire.RETIRE}
                raise retire.Refused(printer.said(LEFT, {**named, "jobs": ", ".join(jobs[:SHOWN_MOST])}))
            continue
        sleep(step)
        answer, method = _asked(session, retiring.DRAINED, controller, again), retiring.DRAINED


def _asked(session: Session, method: str, controller: str, again: Callable[[], Session] | None) -> Mapping[str, object]:
    """method's answer over session; else retire.Refused saying whether the controller holds: UNHELD where it refused
    the hold or says it holds none, STANDS where it says the hold stands, else what retire.drained over again's new
    session reads once (MAYBE where nothing can be read)."""
    from claude_vm.control.client import transport

    try:
        answer = session.call(method, {})
    except transport.Answered as answered:
        why = f"{answered.code}: {answered.message}"
        if answered.code in UNDIGESTED:
            raise _said(STANDS, controller, why) from None
        unheld = method == retiring.HOLD or answered.code == retiring.UNHELD
        raise _said(UNHELD if unheld else MAYBE, controller, why) from None
    except transport.Lost as lost:
        raise _read_again(again, controller, str(lost)) from None
    if not _formed(answer):
        raise _read_again(again, controller, UNREAD)
    assert isinstance(answer, Mapping)
    return answer


def _read_again(again: Callable[[], Session] | None, controller: str, why: str) -> retire.Refused:
    """What retire.drained, which writes nothing, says of the hold once over again's new session, why the answer
    before was not read: the hold standing, none, or MAYBE where it cannot be read."""
    from claude_vm.control.client import transport

    if again is None:
        return _said(MAYBE, controller, why)
    try:
        answer = again().call(retiring.DRAINED, {})
    except transport.Answered as answered:
        words = UNHELD if answered.code == retiring.UNHELD else STANDS if answered.code in UNDIGESTED else MAYBE
        return _said(words, controller, why)
    except transport.Lost:
        return _said(MAYBE, controller, why)
    return _said(STANDS if _formed(answer) else MAYBE, controller, why)


def _said(words: str, controller: str, why: str) -> retire.Refused:
    said = one_line(why, 400).removeprefix("error: ").rstrip(".")
    return retire.Refused(printer.said(words, {"controller": controller, "why": said, "retire": retire.RETIRE}))


def _formed(answer: object) -> bool:
    if not isinstance(answer, Mapping) or not isinstance(answer.get("jobs"), list):
        return False
    digest = answer.get("digest")
    return isinstance(digest, str) and len(digest) == 64 and all(_job(each) is not None for each in answer["jobs"])


def _job(each: object) -> str | None:
    if not isinstance(each, Mapping):
        return None
    ident, kind, holds = each.get("id"), each.get("kind"), each.get("holds")
    if not (isinstance(ident, str) and isinstance(kind, str) and isinstance(holds, list)):
        return None
    if not all(isinstance(one, str) for one in holds):
        return None
    machines = _machines(holds)
    return f"{one_line(kind, 40)} {one_line(ident, 40)}" + (f" on {', '.join(machines)}" if machines else "")


def _cancelled(answer: Mapping[str, object], controller: str, say: Callable[[str], None]) -> None:
    listed = answer.get("cancelled")
    machines = [one_line(each, 80) for each in listed if isinstance(each, str)] if isinstance(listed, list) else []
    if machines:
        say(CANCELLED.format(controller=controller, count=len(machines), machines=", ".join(machines[:SHOWN_MOST])))


def _jobs(answer: Mapping[str, object]) -> tuple[str, ...]:
    listed = answer.get("jobs")
    assert isinstance(listed, list)
    return tuple(str(_job(each)) for each in listed)


def _machines(holds: Sequence[str]) -> list[str]:
    named: list[str] = []
    for resource in holds:
        kind, _, rest = resource.partition(":")
        if kind == "vm":
            named.append(one_line(rest.rpartition("/")[2], 63))
        elif kind == "vms":
            named.append(f"every VM of {one_line(rest, 63)}")
        elif kind == "machine":
            named.append(one_line(rest, 80))
    return named
