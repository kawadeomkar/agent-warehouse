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
UNREAD: Final = "it answered in a form this aw does not read"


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
) -> retire.Hold:
    """The controller held over session and drained (retire.hold, then retire.drained each step seconds, most seconds
    at most): its Hold, the store's digest the last answer's. retire.Refused, exit 2, naming the jobs still open at the
    deadline, or why the controller did not hold; say is given each change of the jobs waited for."""
    started = clock()
    answer = _asked(session, retiring.HOLD, controller)
    waited: tuple[str, ...] = ()
    while True:
        jobs = _jobs(answer)
        if not jobs:
            return retire.Hold(HELD.format(controller=controller), str(answer["digest"]))
        if jobs != waited:
            waited = jobs
            say(WAITING.format(controller=controller, count=len(jobs), jobs=", ".join(jobs[:SHOWN_MOST])))
        if clock() - started >= most:
            answer = _asked(session, retiring.DRAINED, controller)
            jobs = _jobs(answer)
            if jobs:
                named = {"controller": controller, "count": len(jobs), "seconds": int(most), "retire": retire.RETIRE}
                raise retire.Refused(printer.said(LEFT, {**named, "jobs": ", ".join(jobs[:SHOWN_MOST])}))
            continue
        sleep(step)
        answer = _asked(session, retiring.DRAINED, controller)


def _asked(session: Session, method: str, controller: str) -> Mapping[str, object]:
    from claude_vm.control.client import transport

    try:
        answer = session.call(method, {})
    except transport.Answered as answered:
        why = f"{answered.code}: {answered.message}"
    except transport.Lost as lost:
        why = str(lost)
    else:
        if _formed(answer):
            assert isinstance(answer, Mapping)
            return answer
        why = UNREAD
    said = {
        "controller": controller,
        "why": one_line(why, 400).removeprefix("error: ").rstrip("."),
        "retire": retire.RETIRE,
    }
    raise retire.Refused(printer.said(UNHELD, said))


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
