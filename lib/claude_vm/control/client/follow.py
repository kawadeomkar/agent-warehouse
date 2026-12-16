"""A job followed from the controller: job.follow from the last sequence number drawn, each job.event drawn once and
in order until job.ended; a connection that ends is opened again (TRIES times since the last event drawn, backing off)
and followed from that number. The first Ctrl-C sends job.cancel and keeps following; the second stops following,
the job going on (§16.11)."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from claude_vm.control.client.transport import Answered, Lost, Session

FOLLOW: Final = "job.follow"
EVENT: Final = "job.event"
ENDED: Final = "job.ended"
CANCEL: Final = "job.cancel"
TRIES: Final = 3
BACKOFF: Final = 1.0
CANCELLING: Final = "Stopping job {job} on the controller: Ctrl-C again stops following it, and it goes on stopping."
UNCANCELLED: Final = "The controller {release} cannot stop a job from here: following job {job} stops, and it goes on."


@dataclass(frozen=True)
class Followed:
    """How a follow ended: the job's state where it ended, the last sequence number drawn, and why it ended short:
    stopped by a second Ctrl-C (or a first the controller cannot act on), or lost past TRIES."""

    state: str | None
    seq: int
    stopped: bool = False
    lost: str = ""


def follow(
    job: str,
    draw: Callable[[Mapping[str, object]], None],
    reopen: Callable[[], Session],
    session: Session | None = None,
    *,
    after: int = 0,
    say: Callable[[str], None] = print,
    tries: int = TRIES,
    backoff: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Followed:
    """job followed past after on session (one from reopen where None), each event handed to draw: how it ended.
    Answered where the controller refuses the follow itself."""
    step = BACKOFF if backoff is None else backoff
    last, following, asked, interrupts, left, pause = after, False, False, 0, tries, 0.0
    while True:
        try:
            if pause:
                pause, waited = 0.0, pause
                sleep(waited)
            if session is None:
                session = reopen()
            if not following:
                session.call(FOLLOW, {"id": job, "after": last})
                following = True
            if asked:
                asked = False
                if CANCEL not in session.hello.extensions:
                    say(UNCANCELLED.format(release=session.hello.release, job=job))
                    return Followed(None, last, stopped=True)
                try:
                    session.call(CANCEL, {"id": job})
                except Answered:
                    pass
                say(CANCELLING.format(job=job))
            message = session.notice()
            params = message.get("params")
            if not isinstance(params, dict) or params.get("id") != job:
                continue
            if message.get("method") == ENDED:
                state = params.get("state")
                return Followed(state if isinstance(state, str) else None, last)
            seq, event = params.get("seq"), params.get("event")
            if message.get("method") == EVENT and type(seq) is int and seq > last and isinstance(event, dict):
                last, left = seq, tries
                draw(event)
        except KeyboardInterrupt:
            interrupts += 1
            if interrupts > 1:
                return Followed(None, last, stopped=True)
            asked = True
        except Lost as lost:
            session, following = None, False
            if left <= 0:
                return Followed(None, last, lost=lost.why)
            pause = step * 2 ** (tries - left)
            left -= 1
