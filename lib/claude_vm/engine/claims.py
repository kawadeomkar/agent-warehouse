"""A run's line on a machine, its record's job (card G22; docs/architecture/engine.md §16.4): `this(job)` the line of
this run, `take` it written where a deploy begins to change a VM, by machine_claims' rule, and `give_back` it cleared
at that VM's end; `stand_back` the same rule for a run that writes no line (destroy, code); `again` the run's own line
with --take-over, `rerun` it without, the line a failure says to run again, with `given_again` the sentence naming the
settings it leaves out; and `said` the sentence for another computer's line met."""

from __future__ import annotations

import dataclasses
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from ..fleet.opened import Refused
from ..pve import record as block
from ..pve.record import Claim
from ..runs import computer
from ..schema.printer import said as filled
from ..schema.words import Line
from . import record

if TYPE_CHECKING:
    from ..pve.client import Proxmox
    from ..pve.ownership import Owned
    from ..runs.job import Job

__all__ = [
    "INFORM",
    "REFUSE",
    "Claim",
    "Claimed",
    "again",
    "give_back",
    "given",
    "given_again",
    "rerun",
    "said",
    "stand_back",
    "take",
    "this",
]

RULES = ("inform", "refuse")
INFORM, REFUSE = RULES
AGAIN = 10.0
STAMP = "%Y-%m-%dT%H:%M:%SZ"

REFUSED = (
    "{name}: {met} is recorded on it, and machine_claims is refuse, so this run stands back. Once that run has ended,"
    " or where its computer left the line behind, {line} takes it over"
)
INFORMED = (
    "{name}: {met} is recorded on it, so two runs may be changing it: this one goes on, as machine_claims: inform has"
    " it, and leaves that run's line in place"
)
TAKEN = "{name}: {met} was recorded on it, and --take-over put this run's line in its place"
GOES_ON = (
    "{name}: {met} is recorded on it, so two runs may be changing it: this one goes on, as machine_claims: inform has"
    " it"
)
PASSED = "{name}: {met} is recorded on it, and --take-over goes on past it"
CONTESTED = "{name}: {why}. {line} runs it again."
GIVEN_AGAIN = "; give it its --set values again: {settings}"
SET_AGAIN = " That line leaves out this run's --set values: give them again ({settings})."
UNASKED = ("names", "name", "host", "set")


class Claimed(Exception):
    """Another computer's line met under machine_claims: refuse, with no --take-over: `met`, that line."""

    def __init__(self, met: Claim) -> None:
        self.met = met
        super().__init__(met.said())


def this(job: Job) -> Claim:
    """job's line: its ID, this computer's name and own ID (made at its first use, runs/computer.py), and the pid and
    start its job.json records. Refused, before any VM is changed, where either cannot be read or the ID kept."""
    found = job.read()
    pid, started = found.get("pid"), found.get("started")
    if not isinstance(pid, int) or isinstance(pid, bool) or not isinstance(started, (int, float)):
        raise Refused(f"job {job.id}'s record names no pid and start, so no VM is given this run's line")
    try:
        own = computer.own(Path(job.folder).parent.parent)
    except (OSError, ValueError) as error:
        raise Refused(f"this computer's ID could not be kept, so no VM is given this run's line: {error}") from None
    return Claim(job.id, block.here(), own, pid, time.strftime(STAMP, time.gmtime(started)))


def _theirs(held: Claim | None, mine: Claim) -> Claim | None:
    return held if held is not None and held.job != mine.job and held.computer_id != mine.computer_id else None


def take(
    client: Proxmox, vm: Owned, mine: Claim, rule: str, take_over: bool, stop: threading.Event | None = None
) -> Claim | None:
    """mine written as vm's job line under the digest of the read, where the line read is none, this computer's or
    another's that take_over clears; another's left in place under inform. The other computer's line met, else None.
    Claimed under refuse without take_over, nothing sent; record.write's errors as it raises them."""
    if rule not in RULES:
        raise ValueError(f"machine_claims is one of {', '.join(RULES)}")
    met: list[Claim | None] = [None]

    def change(now: record.Record | None) -> record.Record | None:
        met[0] = None
        if now is None:
            return None
        theirs = _theirs(block.claim(now.job), mine)
        if theirs is not None:
            met[0] = theirs
            if not take_over and rule == REFUSE:
                raise Claimed(theirs)
            if not take_over:
                return None
        line = mine.line()
        return None if now.job == line else dataclasses.replace(now, job=line)

    record.write(client, vm, change, stop)
    return met[0]


def give_back(client: Proxmox, vm: Owned, mine: Claim) -> None:
    """vm's job line cleared under the digest of the read, where it is still mine's job; nothing sent where not."""

    def change(now: record.Record | None) -> record.Record | None:
        if now is None or block.job_of(now.job) != mine.job:
            return None
        return dataclasses.replace(now, job="")

    record.write(client, vm, change)


def stand_back(name: str, now: record.Record | None, mine: Claim, rule: str, take_over: bool, line: Line) -> str:
    """For a run that writes no line (destroy, code): another computer's line on now, the VM name's record, met by
    rule. Claimed under refuse without take_over; else the sentence that says it, "" where none was met."""
    if rule not in RULES:
        raise ValueError(f"machine_claims is one of {', '.join(RULES)}")
    theirs = _theirs(None if now is None else block.claim(now.job), mine)
    if theirs is None:
        return ""
    if rule == REFUSE and not take_over:
        raise Claimed(theirs)
    return said(name, theirs, rule, take_over, line, writes=False)


def again(verb: str, asked: Mapping[str, object], host_flag: str | None, **fixed: object) -> Line:
    """The run's own line, its options as asked but its names, which fixed gives, with --take-over: the line a
    refusal offers. A value asked as nothing (None, False, "", empty) is left out, and so is --set, whose values the
    printer never prints."""
    return rerun(verb, asked, host_flag, **fixed, take_over=True)


def rerun(verb: str, asked: Mapping[str, object], host_flag: str | None, **fixed: object) -> Line:
    """The run's own line as again makes it, with no --take-over but where fixed gives it: the line a failure says to
    run again."""
    kept = {key: value for key, value in asked.items() if key not in (*UNASKED, "take_over") and not _nothing(value)}
    return Line(verb, {**kept, **fixed}, host_flag=host_flag)


def given_again(text: str, asked: Mapping[str, object]) -> str:
    """text, a sentence that names a line of rerun's, and the sentence naming the settings the run's --set gave
    (given, machine_claims among them), which that line leaves out, where it gave any."""
    settings = given(asked, over=False)
    return text + SET_AGAIN.format(settings=", ".join(settings)) if settings else text


def _nothing(value: object) -> bool:
    return value is None or value is False or (isinstance(value, (str, Sequence)) and not value)


def given(asked: Mapping[str, object], over: bool = True) -> tuple[str, ...]:
    """The settings the run's --set gave (asked's set, its words), by name alone, each once: what a line leaves out,
    but, for a line with --take-over (over), machine_claims, which --take-over goes on past under either rule."""
    words = asked.get("set") or ()
    names = [str(word).partition("=")[0] for word in words] if isinstance(words, (list, tuple)) else []
    return tuple(dict.fromkeys(name for name in names if name and not (over and name == "machine_claims")))


def said(
    name: str, met: Claim, rule: str, take_over: bool, line: Line, writes: bool = True, settings: Sequence[str] = ()
) -> str:
    """The sentence for met, another computer's line on the VM name: refused, taken over (or gone on past, where the
    run writes no line), or gone on beside. A refusal names each of settings, which line leaves out (given)."""
    fields: Mapping[str, object] = {"name": name, "met": met.said(), "line": line, "settings": ", ".join(settings)}
    if take_over:
        return filled(TAKEN if writes else PASSED, fields)
    if rule == REFUSE:
        return filled(REFUSED + GIVEN_AGAIN if settings else REFUSED, fields)
    return filled(INFORMED if writes else GOES_ON, fields)
