"""A job followed from the controller: job.follow from the last sequence number drawn, each job.event drawn once and
in order until job.ended; a connection that ends is opened again (TRIES times since the last event drawn, backing off)
and followed from that number. The first Ctrl-C sends job.cancel (again after a reopen where the connection ended
before its answer), or only waits for the job's end, or stops following, as the caller asks; the second stops
following, the job going on (§16.11)."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from claude_vm.control.client.transport import Answered, Lost, Session, Skewed

FOLLOW: Final = "job.follow"
EVENT: Final = "job.event"
ENDED: Final = "job.ended"
CANCEL: Final = "job.cancel"
FOLLOWED: Final = "job.followed"
ENDS: Final = frozenset({"succeeded", "failed", "cancelled", "declined", "lost"})
ASKS: Final = "asks"
WAITS: Final = "waits"
STOPS: Final = "stops"
TRIES: Final = 3
BACKOFF: Final = 1.0
CANCELLING: Final = "Stopping job {job} on the controller: Ctrl-C again stops following it, and it goes on stopping."
NOT_SENT: Final = (
    "Job {job} is set to stop on the controller, but no stop has reached its run yet: Ctrl-C again stops following it."
)
UNCANCELLED: Final = "The controller {release} cannot stop a job from here: following job {job} stops, and it goes on."
WAITING: Final = "Stopping once job {job} ends on the controller: Ctrl-C again stops following it, and it goes on."


@dataclass(frozen=True)
class Followed:
    """How a follow ended: the job's state where it ended, the last sequence number drawn, whether a first Ctrl-C was
    pressed before it ended (interrupted), and why it ended short: stopped by a second Ctrl-C (or a first the
    controller cannot act on), lost past TRIES, or a reopen that met a controller of another schema (skewed)."""

    state: str | None
    seq: int
    stopped: bool = False
    lost: str = ""
    skewed: str = ""
    interrupted: bool = False


def follow(
    job: str,
    draw: Callable[[Mapping[str, object]], None],
    reopen: Callable[[], Session],
    session: Session | None = None,
    *,
    after: int = 0,
    cancel: bool = False,
    say: Callable[[str], None] = print,
    tries: int = TRIES,
    backoff: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    first: str = ASKS,
) -> Followed:
    """job followed past after on session (one from reopen where None), each event handed to draw: how it ended. With
    cancel, a first Ctrl-C has been pressed already; first says what one does: ASKS job.cancel, WAITS for the job's
    end, or STOPS following. Answered where the controller refuses the follow itself."""
    step = BACKOFF if backoff is None else backoff
    last, following, asked, interrupts, left, pause = after, False, cancel, int(cancel), tries, 0.0
    while True:
        try:
            if pause:
                pause, waited = 0.0, pause
                sleep(waited)
            if session is None:
                session = reopen()
            if not following:
                sent = session.send(FOLLOW, {"id": job, "after": last})
                following = True
                _followed(session, sent)
            if asked:
                if CANCEL not in session.hello.extensions:
                    say(UNCANCELLED.format(release=session.hello.release, job=job))
                    return Followed(None, last, stopped=True)
                cancelling = _cancelled(session, job)
                asked = False
                if cancelling:
                    say(cancelling)
            message = session.notice()
            params = message.get("params")
            if not isinstance(params, dict) or params.get("id") != job:
                continue
            if message.get("method") == ENDED:
                state = params.get("state")
                if isinstance(state, str) and state in ENDS:
                    return Followed(state, last, interrupted=interrupts > 0)
                raise Lost("the controller stopped relaying the job before it ended")
            seq, event = params.get("seq"), params.get("event")
            if message.get("method") == EVENT and type(seq) is int and seq > last and isinstance(event, dict):
                last, left = seq, tries
                draw(event)
        except KeyboardInterrupt:
            interrupts += 1
            if interrupts > 1 or first == STOPS:
                return Followed(None, last, stopped=True)
            if first == WAITS:
                say(WAITING.format(job=job))
            else:
                asked = True
        except Skewed as skewed:
            return Followed(None, last, skewed=str(skewed), interrupted=interrupts > 0)
        except Lost as lost:
            if session is not None:
                session.end()
            session, following = None, False
            if left <= 0:
                return Followed(None, last, lost=lost.why, interrupted=interrupts > 0)
            pause = step * 2 ** (tries - left)
            left -= 1


def _followed(session: Session, sent: int) -> None:
    """The follow's answer read; one refused as followed already is the same follow, asked again after a Ctrl-C."""
    try:
        session.answer(sent)
    except Answered as answered:
        if answered.code != FOLLOWED:
            raise


def _cancelled(session: Session, job: str) -> str:
    """job.cancel asked: what to say of it, by whether the controller sent the stop; nothing where it refused (the job
    over), whose end the follow then reads."""
    try:
        answer = session.call(CANCEL, {"id": job})
    except Answered:
        return ""
    sent = isinstance(answer, dict) and answer.get("sent") is True
    return (CANCELLING if sent else NOT_SENT).format(job=job)
