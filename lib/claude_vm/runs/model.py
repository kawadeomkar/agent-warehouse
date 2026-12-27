"""A run as a person reads it: a verb's declared stages (runs/stages.py) and the events its run emits (runs/job.py's
emit) made into stages, steps, each machine's state in each, the waits, the reports, the failures, each machine's
outcome and NEXT STEPS, reading and drawing nothing (docs/architecture/engine/8-runs.md §16.8).

`Run(declared, now, machines)` is fed each event in the run's own process, with the time given (`feed(event, now)`),
by the listener the run registers with the job (the live view); nothing here reads a clock, a file or the terminal, and
nothing is kept between two processes. What it gives a drawer (runs/view.py, which draws it with tui/): each stage's
state and its steps', each machine's mark in a stage or a step, elapsed times, the waits and a person's time in them,
the reports and failures in the order said, each machine's outcome and name, the run's own, and `next_steps()`. No
count of tasks is guessed: a stage or a step is done when its event says so.

A machine is keyed by its identity (`agent-warehouse-<SMBIOS UUID>`), as `job.json`'s `machines`, a machine's `end` and
layer 1's step events name it: one key for every event of a machine. The name a person chose rides beside it, as an
event's `name` (layer 1's steps carry it) or as the run's machines given as a mapping of identity to name; the model
keeps each identity's name (`names`, `name(machine)`), and a drawer says the name wherever it says a machine. Every
emitter passes the identity (a workflow, layer 1's reader, a section's wait): an event whose machine is the name the run
keeps for another key, or whose `name` is another key of the run's, would make one machine two rows drawn under one
name, and is refused.

A VM the run is making has no identity until its clone gives it one, and has its row from its first event all the same:
until then its events name it by a stand-in key (job.stand_in(), of a form no identity and no VM's name takes), the
first of them with its `name` (or the run's machines given with it, its name beside it), and one `join` event joins the
two. The join moves everything the model keeps under the stand-in to the identity, in its place (JOINED): the machine's
row in `machines`, its name, its part in every stage and step (with their times and their outcomes so far), when it
ended (the order its end came in), the stage it reached, its waits, its reports, its failures, its outcome, its latest
line and its NEXT STEPS lines; so the identity's events go on where the stand-in's left off, a failure said before the
join is not said again at the machine's end after it, and nothing drawn changes. From then on the stand-in is no key of
the run's: an event that names it is refused, as are a join of a stand-in joined already, of a key that is no stand-in
or none the run knows, a join to a stand-in or to an identity the run keeps anything for, and a stand-in's first event
with no name.

The events, as the run emits them (job.KINDS; their strings are plain, as emit makes them, and a drawer makes them
visible: a tab, a line break and Unicode's format characters stay here):

- `stage`, its text a declared stage's key: with no `outcome` it begins; with `outcome` done, skipped or failed it ends,
  with `why` where it failed, and so does whatever of its steps is still open for it. For one machine, or with no
  machine for every machine of the run: a machine with no part of its own in a stage reads every machine's, where that
  began before the machine's own end, and its own begin while that runs takes its start, so its time goes on. A stage
  that ended reads failed for a machine where a step of it failed for that machine (and for the run, where one did for
  any): the failure wins.
- `step`, its text a step's key and `stage` the key of the stage that declares it: it begins or ends as a stage does,
  and its start begins its stage where that had not begun for its machine (one that has ended for it is not begun
  again, its failure and its time kept). One that ends skipped with no begin is passed over (Part.passed): a step the
  run declared and will never run, which a drawer draws as passed and says nowhere else. A `step` that names no stage
  is a line of a machine's work, such as each of layer 1's events (guest/events.py, its text a task's name): kept as
  that machine's latest line, it begins and ends nothing.
- `report`: kept whole, in the order said, to be printed above the region.
- `waiting`, its text what the run waits for: it opens the wait of its machine and its `section` (a short section's
  wait is another run's, runs/locks.py; one with no section is the person's), in place of one that was open; an empty
  text ends that wait alone, of that machine and that section. A wait also ends when its machine ends, at the cancel
  (`cancel`, when a person stops the run) and at the run's end.
- `next`, a line of NEXT STEPS for its machine and `matter`; an empty line removes it.
- `join`, its machine the identity and its text the stand-in key it joins to it: everything kept under the stand-in is
  kept under the identity from then on (JOINED), and the stand-in names nothing more.
- `end`: with a machine, that machine's outcome (succeeded, failed, cancelled or declined), the stage it reached
  (`stage`, else the last of its own `stage` events, as the job's record keeps it) and why; what of it is still open in
  the stages that are each machine's ends as its outcome says (done, failed, stopped), and so do its waits. With none,
  the run's end: whatever is still open ends, done where the run succeeded and stopped where it failed, was cancelled or
  declined (cut short, never failed), every wait with it, and the run takes no event after it. A declined end, the
  person's answer, is no failure: nothing of it is said as one.

An event of a stage the declaration does not have, a step its stage does not declare, a kind the job has not, an
ending that is not done, skipped or failed, a NEXT STEPS line with no matter, a name that is no str, an event that
names a machine by the name the run keeps for another key or whose name is another key, a join or a stand-in's event
the paragraph on a VM the run is making refuses, and any event after the run's end are refused before anything is kept,
the order of the events counted included. A failure is said once: each step that ended failed; a stage that ended
failed for a machine where no failure of it was said for that machine, and one that ended failed for every machine
where none of it was said at all or where it cut short a part still open; a machine that ended failed where nothing of
it had failed, or where its end cut short a step still open or a stage in which no failure was said for it; and the
run that ended failed, its own `why`, where nothing had failed or where it cut short a part still open. So a machine
that ends failed only because of a failure already said, such as a step's of the stage it is in, says nothing twice,
nor does a run that fails only because its machines did, with nothing left open.

Reused as it stands: run/next_steps.py's ordering. Not reused: run/model.py, whose input is Ansible's plays and which
stays tools/live's. It imports nothing of tui/ (pyproject.toml's import contracts, just lint python).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from claude_vm.run.next_steps import NEXT_STATS
from claude_vm.run.next_steps import next_steps as ordered
from claude_vm.runs.job import KINDS, OUTCOMES, is_stand_in
from claude_vm.runs.stages import Declared, Stage, Step

if TYPE_CHECKING:
    from claude_vm.runs.job import Event

# How a stage or a step ends, as its event says.
ENDS = ("done", "skipped", "failed")
# What of a machine is still open when it ends ends as its outcome says.
BY_OUTCOME = {"succeeded": "done", "failed": "failed", "cancelled": "stopped", "declined": "stopped"}
# What is still open when the run ends: done where it succeeded, else cut short - stopped, never failed: what failed
# said so itself, and the run's own why is said once as its failure.
BY_RUN_OUTCOME = {"succeeded": "done", "failed": "stopped", "cancelled": "stopped", "declined": "stopped"}
# Every state a stage, a step or a machine's mark in one reads: not begun, at it, at it and waiting for the person, and
# each way of ending.
STATES = ("to come", "running", "waiting", *ENDS, "stopped")
# The states of a stage that has ended, which a failed step of it turns to failed.
ENDED = ("done", "skipped", "stopped")
# What a join moves from a machine's stand-in key to its identity, everything the model keeps by machine, each in its
# place (Run._rekey): the row in `machines`, the name, its part in each stage and step (their times and outcomes so
# far), the order its end came in (_Book.ends), the stage it reached, its waits, reports and failures, its outcome, its
# latest line, and its NEXT STEPS lines.
JOINED = (
    "machines",
    "names",
    "parts",
    "ends",
    "reached",
    "waits",
    "reports",
    "failures",
    "outcomes",
    "latest",
    "next",
)


@dataclass
class _Book:
    """What every Progress of one run reads: the number of the event being kept, in the order the events were fed (two
    may share a now), and the number of each machine's end."""

    order: int = 0
    ends: dict[str, int] = field(default_factory=dict)


@dataclass
class Part:
    """One machine's time in a stage or a step, or every machine's (the part of machine None): when it began, and once
    it has ended, when, how (one of ENDS, or stopped) and why; order, the number of the event that made it; passed,
    that it ended skipped with nothing of it begun: passed over, as a run says of a step it will never run."""

    began: float
    ended: float | None = None
    outcome: str | None = None
    why: str = ""
    order: int = 0
    passed: bool = False

    @property
    def state(self) -> str:
        return "running" if self.ended is None else str(self.outcome)

    def close(self, outcome: str, why: str, now: float) -> None:
        self.ended, self.outcome, self.why = now, outcome, why

    def seconds(self, now: float) -> float:
        return (self.ended if self.ended is not None else now) - self.began


class Progress:
    """How far a stage or a step is: a part for each machine that began or ended it on its own, and one for every
    machine (None), which a machine with no part of its own reads where it began before the machine's own end."""

    def __init__(self, spec: Stage | Step, book: _Book) -> None:
        self.spec = spec
        self.book = book
        self.parts: dict[str | None, Part] = {}

    def of(self, machine: str | None) -> Part | None:
        """The part a machine reads: its own, else every machine's where that began before the machine's end (a
        machine that has ended took no part in what began after it); with None, every machine's."""
        if machine is not None and machine in self.parts:
            return self.parts[machine]
        every = self.parts.get(None)
        if machine is None or every is None:
            return every
        end = self.book.ends.get(machine)
        return every if end is None or every.order < end else None

    def open_for(self, machine: str | None) -> bool:
        """Whether it is under way for machine; with None, for any machine at all."""
        if machine is None:
            return any(part.ended is None for part in self.parts.values())
        part = self.of(machine)
        return part is not None and part.ended is None

    def begin(self, machine: str | None, now: float) -> None:
        """Begun for machine, or for every machine: left as it is where it runs, begun again where it had ended; and a
        machine's own begin while the part of every machine's that it reads runs takes that part's start, so its time
        in it goes on."""
        part = self.parts.get(machine)
        if part is not None and part.ended is None:
            return
        read = self.of(machine) if part is None and machine is not None else None
        began = read.began if read is not None and read.ended is None else now
        self.parts[machine] = Part(began, order=self.book.order)

    def close_open(self, outcome: str, why: str, now: float) -> bool:
        """Every part still open ended so; whether there was one."""
        found = [part for part in self.parts.values() if part.ended is None]
        for part in found:
            part.close(outcome, why, now)
        return bool(found)

    def end(self, machine: str | None, outcome: str, why: str, now: float) -> bool:
        """Ended for machine, or with None for every machine; whether anything ended. A machine with no part of its own
        gets one from when every machine's began, or from now; a part that has ended is left as it is."""
        if machine is None:
            closed = self.close_open(outcome, why, now)
            if None in self.parts:
                return closed
            began = min((part.began for part in self.parts.values()), default=now)
            passed = outcome == "skipped" and not self.parts
            self.parts[None] = Part(began, now, outcome, why, order=self.book.order, passed=passed)
            return True
        own = self.parts.get(machine)
        if own is not None:
            if own.ended is not None:
                return False
            own.close(outcome, why, now)
            return True
        every = self.parts.get(None)
        began = every.began if every is not None else now
        passed = outcome == "skipped" and every is None
        self.parts[machine] = Part(began, now, outcome, why, order=self.book.order, passed=passed)
        return True

    @property
    def state(self) -> str:
        """to come, running, or how it ended: failed or stopped where any part did, skipped where every part was, else
        done; its own parts alone. Waiting, and a stage's failed step, are the run's to say (Run.state), from its waits
        and its steps."""
        if not self.parts:
            return "to come"
        states = {part.state for part in self.parts.values()}
        if "running" in states:
            return "running"
        for each in ("failed", "stopped"):
            if each in states:
                return each
        return "skipped" if states == {"skipped"} else "done"

    @property
    def passed(self) -> bool:
        """Whether every part of it was passed over (Part.passed): ended skipped, none of it begun."""
        return bool(self.parts) and all(part.passed for part in self.parts.values())

    def began(self) -> float | None:
        return min((part.began for part in self.parts.values()), default=None)

    def ended(self) -> float | None:
        if not self.parts or self.open_for(None):
            return None
        return max(part.ended for part in self.parts.values() if part.ended is not None)

    def seconds(self, now: float) -> float:
        """From its first part's start to its last part's end, or to now while it runs; 0 before it begins."""
        began, ended = self.began(), self.ended()
        if began is None:
            return 0.0
        return (ended if ended is not None else now) - began


class StageProgress(Progress):
    """A stage's progress, with each of its declared steps', in their order."""

    def __init__(self, spec: Stage, book: _Book) -> None:
        super().__init__(spec, book)
        self.stage = spec
        self.steps: dict[str, Progress] = {step.key: Progress(step, book) for step in spec.steps}


@dataclass
class Wait:
    """A wait: whose (machine None: the run's), the short section it is for (None: the person's), what is waited for,
    what its event carried (a page, a section), the stage and the step its machine was at when it began, and when it
    began and ended."""

    machine: str | None
    section: str | None
    text: str
    data: Mapping[str, object]
    stage: str | None
    step: str | None
    since: float
    until: float | None = None

    @property
    def yours(self) -> bool:
        """Whether it waits for the person: every wait but a short section's, which waits for another run."""
        return self.section is None

    def seconds(self, now: float) -> float:
        return (self.until if self.until is not None else now) - self.since


@dataclass(frozen=True)
class Report:
    """A report, whole, as said: about which machine (None: the run), its text, what its event carried, and when."""

    machine: str | None
    text: str
    data: Mapping[str, object]
    at: float


@dataclass(frozen=True)
class Failure:
    """A failure, said once: the stage and the step (None: the stage's, or the machine's or the run's own) it was in,
    whose (None: every machine's, or the run's), why, how long the failed part had run, and when."""

    stage: str | None
    step: str | None
    machine: str | None
    why: str
    seconds: float
    at: float


@dataclass(frozen=True)
class MachineEnd:
    """A machine's outcome: succeeded, failed, cancelled or declined, the stage it reached, why, and when."""

    outcome: str
    stage: str | None
    why: str
    at: float


@dataclass(frozen=True)
class Line:
    """The latest line of a machine's work (a `step` that names no stage): its text, the stage and step the machine was
    at, and when."""

    text: str
    stage: str | None
    step: str | None
    at: float


class Run:
    """A run as a person reads it, from its declared stages and the events it emits, fed in order with the time given.
    machines are those the run was given, by identity, in their order: an iterable of identities, or a mapping of each
    identity to the name a person chose; a machine not yet made by its stand-in key, with its name. A machine an event
    names that is not one is added after them, where it names it in work that is each machine's, but never by the name
    the run keeps for another key (refused, as is a name that is another key): one machine, one row, which a join keeps
    when the stand-in's machine gets its identity."""

    def __init__(self, declared: Declared, now: float, machines: Iterable[str] | Mapping[str, str] = ()) -> None:
        if not isinstance(declared, Declared):
            raise TypeError("a run is made from a Declared")
        self.declared = declared
        self.began = now
        self.machines: list[str] = []
        # The name a person chose for each identity, as given or as an event's `name` said it.
        self.names: dict[str, str] = {}
        # Each stand-in joined, with the identity it was joined to: a key that names nothing any more.
        self._joined: dict[str, str] = {}
        given = machines.items() if isinstance(machines, Mapping) else ((machine, None) for machine in machines)
        for machine, name in given:
            if not isinstance(machine, str) or not isinstance(name, (str, type(None))):
                raise TypeError("a run's machines are identities, each a str, with a name, a str, where one is given")
            if is_stand_in(machine) and not name:
                raise ValueError(f"{machine!r} is a machine not yet made, given with no name: it comes with its name")
            self._one_row(machine, name)
            self._learn(machine)
            if name:
                self.names[machine] = name
        self._book = _Book()
        self.stages: dict[str, StageProgress] = {
            stage.key: StageProgress(stage, self._book) for stage in declared.stages
        }
        self.waits: list[Wait] = []
        self.reports: list[Report] = []
        self.failures: list[Failure] = []
        self.outcomes: dict[str, MachineEnd] = {}
        self.latest: dict[str | None, Line] = {}
        # NEXT STEPS: (machine, matter): line, in the order recorded.
        self._next: dict[tuple[str | None, str], str] = {}
        # The stage of each machine's own last `stage` event, as the job's record keeps it.
        self._reached: dict[str, str] = {}
        # When a person stopped the run (cancel), and how the run ended (its end event).
        self.stopping: float | None = None
        self.ended: float | None = None
        self.outcome: str | None = None
        self.exit: int | None = None
        self.why = ""

    # --- the events ----------------------------------------------------------------------------------------------
    def feed(self, event: Event, now: float) -> None:
        """One event of the run, at now: checked, then kept. Refused, with nothing kept, as the module says."""
        if self.ended is not None:
            raise ValueError("the run has ended: it takes no event after its end")
        if event.kind not in KINDS:
            raise ValueError(f"{event.kind!r} is no kind of event: one of {', '.join(KINDS)}")
        if event.machine is not None and not isinstance(event.machine, str):
            raise TypeError("an event's machine is a str or None")
        if not isinstance(event.text, str):
            raise TypeError("an event's text is a str")
        name = event.data.get("name")
        if name is not None and not isinstance(name, str):
            raise TypeError("a machine's name is a str")
        if event.machine in self._joined:
            raise ValueError(
                f"{event.machine!r} was joined to {self._joined[event.machine]!r}: every event after a machine's join"
                " names its identity"
            )
        if event.kind != "join" and is_stand_in(event.machine) and event.machine not in self.names and not name:
            raise ValueError(
                f"{event.machine!r} names a machine not yet made for the first time: its first event says its name"
                " (name=)"
            )
        self._one_row(event.machine, name)
        getattr(self, f"_on_{event.kind}")(event.machine, event.text, event.data, now)
        if name and event.machine is not None:
            self.names[event.machine] = name
        self._book.order += 1

    def cancel(self, now: float) -> None:
        """A person stopped the run (a Ctrl-C, a cancel): every wait ends now, since nobody is asked any more, and the
        run reads stopping until its end. Nothing once it has ended."""
        if self.ended is not None:
            return
        if self.stopping is None:
            self.stopping = now
        for wait in self.waiting():
            wait.until = now

    def _on_stage(self, machine: str | None, key: str, data: Mapping[str, object], now: float) -> None:
        stage = self._declared(key)
        outcome, why = _ending(data), _why(data)
        self._learn_in(stage.spec, machine)
        if machine is not None:
            self._reached[machine] = key
        if outcome is None:
            stage.begin(machine, now)
            return
        # Ended for every machine, it cuts short what is still open of it; its failure is then said for those parts.
        cut = machine is None and (stage.open_for(None) or any(step.open_for(None) for step in stage.steps.values()))
        for step in stage.steps.values():
            if machine is None:
                step.close_open(outcome, why, now)
            elif step.open_for(machine):
                step.end(machine, outcome, why, now)
        part = stage.of(machine)
        if stage.end(machine, outcome, why, now) and outcome == "failed" and (cut or not self._failed(key, machine)):
            seconds = part.seconds(now) if part is not None else 0.0
            self.failures.append(Failure(key, None, machine, why, seconds, now))

    def _on_step(self, machine: str | None, key: str, data: Mapping[str, object], now: float) -> None:
        stage_key = data.get("stage")
        if stage_key is None:
            self._learn(machine)
            self.latest[machine] = Line(key, *self._where(machine), now)
            return
        if not isinstance(stage_key, str):
            raise TypeError("a step names its stage by its key, a str")
        stage = self._declared(stage_key)
        step = stage.steps.get(key)
        if step is None:
            declared = ", ".join(stage.steps) or "none"
            raise ValueError(f"{key!r} is no step of stage {stage_key!r}, which declares {declared}")
        outcome, why = _ending(data), _why(data)
        self._learn_in(stage.spec, machine)
        if outcome is None:
            # Its start begins its stage only where that had not begun for its machine: one that has ended for it stays
            # as it ended, its failure and its time kept.
            if stage.of(machine) is None:
                stage.begin(machine, now)
            step.begin(machine, now)
            return
        part = step.of(machine)
        if step.end(machine, outcome, why, now) and outcome == "failed":
            seconds = part.seconds(now) if part is not None else 0.0
            self.failures.append(Failure(stage_key, key, machine, why, seconds, now))

    def _on_report(self, machine: str | None, text: str, data: Mapping[str, object], now: float) -> None:
        self._learn(machine)
        if text:
            self.reports.append(Report(machine, text, dict(data), now))

    def _on_waiting(self, machine: str | None, text: str, data: Mapping[str, object], now: float) -> None:
        section = data.get("section")
        if section is not None and not isinstance(section, str):
            raise TypeError("a wait's section is named by a str")
        self._learn(machine)
        for wait in self.waiting():
            if (wait.machine, wait.section) == (machine, section):
                wait.until = now
        if text:
            self.waits.append(Wait(machine, section, text, dict(data), *self._where(machine), now))

    def _on_next(self, machine: str | None, text: str, data: Mapping[str, object], now: float) -> None:
        matter = data.get("matter")
        if not isinstance(matter, str) or not matter:
            raise ValueError("a NEXT STEPS line names its matter")
        self._learn(machine)
        if text:
            self._next[(machine, matter)] = text
        else:
            self._next.pop((machine, matter), None)

    def _on_join(self, machine: str | None, stand: str, data: Mapping[str, object], now: float) -> None:
        """The stand-in key of a machine not yet made (the text) joined to its identity (the machine): checked whole,
        then everything kept under the stand-in kept under the identity (_rekey)."""
        if machine is None or is_stand_in(machine):
            raise ValueError("a join names the machine's identity, the key every later event of it names")
        if not is_stand_in(stand):
            raise ValueError(f"a join's text is the stand-in key it joins to the identity, and {stand!r} is none")
        if stand in self._joined:
            raise ValueError(f"{stand!r} was joined to {self._joined[stand]!r} already: a stand-in is joined once")
        if stand not in self.names:
            raise ValueError(f"{stand!r} is no machine of the run's: its first event names it with its name")
        if self._holds(machine):
            raise ValueError(f"the run keeps {machine!r} for another machine, so it is never the identity of {stand!r}")
        self._rekey(stand, machine)
        self._joined[stand] = machine

    def _on_end(self, machine: str | None, text: str, data: Mapping[str, object], now: float) -> None:
        outcome = data.get("outcome")
        if outcome not in OUTCOMES:
            raise ValueError(f"an end says its outcome: one of {', '.join(OUTCOMES)}")
        assert isinstance(outcome, str)
        if machine is not None:
            closed = BY_OUTCOME[outcome]
            stage = data.get("stage", self._reached.get(machine))
            if stage is not None and not isinstance(stage, str):
                raise TypeError("a machine's end names its stage by its key, a str")
            self._learn(machine)
            # From here the machine reads no part of every machine's that begins later (Progress.of).
            self._book.ends.setdefault(machine, self._book.order)
            # The host's own stages (the template's) are no machine's to end. A step it cuts short counts always; a
            # stage only where nothing of that stage was said for the machine: a step of it that failed said why.
            cut = False
            for progress in (each for each in self.stages.values() if each.stage.each_machine):
                for step in progress.steps.values():
                    if step.open_for(machine):
                        cut = step.end(machine, closed, text, now) or cut
                if progress.open_for(machine):
                    ended = progress.end(machine, closed, text, now)
                    cut = cut or (ended and not self._failed(progress.spec.key, machine))
            for wait in self.waiting():
                if wait.machine == machine:
                    wait.until = now
            self.outcomes[machine] = MachineEnd(outcome, stage, text, now)
            # Its why, said where nothing of it had failed, or where its end cut short a part still open (which then
            # reads failed) of which nothing was said yet, as the run's end and a stage's end for every machine say
            # theirs.
            if outcome == "failed" and (cut or not any(failure.machine == machine for failure in self.failures)):
                self.failures.append(Failure(stage, None, machine, text, now - self.began, now))
            return
        status = data.get("exit")
        if status is not None and (not isinstance(status, int) or isinstance(status, bool)):
            raise TypeError("the run's exit status is an int")
        closed = BY_RUN_OUTCOME[outcome]
        where = self.running_stage()
        cut = False
        for progress in self.stages.values():
            for step in progress.steps.values():
                cut = step.close_open(closed, text, now) or cut
            cut = progress.close_open(closed, text, now) or cut
        for wait in self.waiting():
            wait.until = now
        # The run's own why, said where nothing had failed, or where it cut short a part still open: a run that fails
        # only because its machines did has said why already.
        if outcome == "failed" and (cut or not self.failures):
            self.failures.append(Failure(where, None, None, text, now - self.began, now))
        self.ended, self.outcome, self.exit, self.why = now, outcome, status, text

    # --- what it gives a drawer ------------------------------------------------------------------------------
    def progress(self, stage: str, step: str | None = None) -> Progress:
        """A stage's progress, or one of its steps'; KeyError for one the declaration does not have."""
        found = self.stages[stage]
        return found if step is None else found.steps[step]

    def state(self, stage: str, step: str | None = None) -> str:
        """A stage's or a step's state, one of STATES: waiting where it runs and a wait for the person is open there;
        failed where a stage has ended and a step of it failed for any machine."""
        found = self.progress(stage, step).state
        if found == "running" and any(self._at(wait, stage, step) for wait in self.waiting() if wait.yours):
            return "waiting"
        if step is None and found in ENDED and self._step_failed(stage, None):
            return "failed"
        return found

    def mark(self, machine: str, stage: str, step: str | None = None) -> str:
        """machine's state in a stage or a step, one of STATES: its own part's, else every machine's where that began
        before the machine's end, else to come; waiting where it runs and a wait of its own for the person is open
        there; failed where a stage has ended for it and a step of it failed for it."""
        part = self.progress(stage, step).of(machine)
        if part is None:
            return "to come"
        if part.ended is None:
            waits = (wait for wait in self.waiting() if wait.yours and wait.machine == machine)
            return "waiting" if any(self._at(wait, stage, step) for wait in waits) else "running"
        if step is None and part.state in ENDED and self._step_failed(stage, machine):
            return "failed"
        return part.state

    def name(self, machine: str) -> str:
        """The name a person chose for a machine, which a drawer says: as given or as an event said it, else its
        key."""
        return self.names.get(machine, machine)

    def marks(self, stage: str, step: str | None = None) -> dict[str, str]:
        """Each machine of the run's mark in a stage or a step, in the run's order; none for a stage whose work is not
        each machine's."""
        if not self.stages[stage].stage.each_machine:
            return {}
        return {machine: self.mark(machine, stage, step) for machine in self.machines}

    def running(self) -> list[str]:
        """The stages under way, in their declared order."""
        return [key for key, progress in self.stages.items() if progress.state == "running"]

    def running_stage(self) -> str | None:
        """The stage the run is at: the last under way that is not quiet, else the last under way, else None."""
        found = self.running()
        loud = [key for key in found if not self.stages[key].stage.quiet]
        return (loud or found or [None])[-1]

    def seconds(
        self, now: float, stage: str | None = None, step: str | None = None, machine: str | None = None
    ) -> float:
        """Elapsed time: the run's, from its start to its end or now; or a stage's or a step's, every machine's or one
        machine's (0 where it has not begun)."""
        if stage is None:
            return (self.ended if self.ended is not None else now) - self.began
        progress = self.progress(stage, step)
        if machine is None:
            return progress.seconds(now)
        part = progress.of(machine)
        return part.seconds(now) if part is not None else 0.0

    def waiting(self) -> list[Wait]:
        """The waits still open, in the order they began."""
        return [wait for wait in self.waits if wait.until is None]

    def waiting_for_you(self) -> bool:
        """Whether the run waits for the person now."""
        return any(wait.yours for wait in self.waiting())

    def waited(self, now: float, stage: str | None = None, step: str | None = None) -> float:
        """The person's time: every wait for the person, or those that began at a stage or a step, to their end or
        now."""
        return sum(
            wait.seconds(now) for wait in self.waits if wait.yours and (stage is None or self._at(wait, stage, step))
        )

    def next_records(self) -> list[dict[str, str | None]]:
        """NEXT STEPS' records, `{machine, matter, line}`, in the order first recorded, as the job's record keeps
        them."""
        return [{"machine": machine, "matter": matter, "line": line} for (machine, matter), line in self._next.items()]

    def next_steps(self) -> list[str]:
        """NEXT STEPS' lines in their order (run/next_steps.py's function, by its MATTERS): by machine, by the name a
        person chose, the run's own first, then by matter, each line once."""
        records: dict[str, dict[str, str]] = {}
        for (machine, matter), line in self._next.items():
            records.setdefault("" if machine is None else self.name(machine), {})[matter] = line
        return ordered({NEXT_STATS[0]: records})

    # --- within ----------------------------------------------------------------------------------------------
    def _declared(self, key: str) -> StageProgress:
        found = self.stages.get(key)
        if found is None:
            raise ValueError(f"{key!r} is no stage of {self.declared.title}: one of {', '.join(self.stages)}")
        return found

    def _one_row(self, machine: str | None, name: str | None) -> None:
        """Refused where an event, or a machine given, would make one machine two rows drawn under one name: its key is
        the name the run keeps for another key, or its name is another key of the run's. Every emitter passes the
        identity."""
        if machine is None:
            return
        for key, kept in self.names.items():
            if key != machine and kept == machine:
                raise ValueError(
                    f"{machine!r} is the name of a machine the run keys by {key!r}: an event names a machine by its"
                    " key, its identity, and its name beside it"
                )
        if name and name != machine and name in self.machines:
            raise ValueError(
                f"{name!r} is the key of another machine of the run, so never the name of {machine!r}: an event names"
                " a machine by its key, its identity, and its name beside it"
            )

    def _progresses(self) -> Iterator[Progress]:
        """Every stage's progress and every step's."""
        for progress in self.stages.values():
            yield progress
            yield from progress.steps.values()

    def _holds(self, key: str) -> bool:
        """Whether the run keeps anything under key: any of what a join moves (JOINED)."""
        return (
            key in self.machines
            or key in self.names
            or any(key in progress.parts for progress in self._progresses())
            or key in self._book.ends
            or key in self._reached
            or any(each.machine == key for each in (*self.waits, *self.reports, *self.failures))
            or key in self.outcomes
            or key in self.latest
            or any(machine == key for machine, _ in self._next)
        )

    def _rekey(self, old: str, new: str) -> None:
        """Everything the run keeps under old kept under new, each in its place, so that the order of each (a row, a
        report, a NEXT STEPS line) is as it was: each of JOINED, in its order."""

        def renamed[K, V](found: dict[K, V], old: K, new: K) -> None:
            kept = [(new if key == old else key, value) for key, value in found.items()]
            found.clear()
            found.update(kept)

        # machines: the row, where it was.
        self.machines[:] = [new if machine == old else machine for machine in self.machines]
        # names
        renamed(self.names, old, new)
        # parts: the machine's own part in each stage and each step, with its times and how it ended.
        for progress in self._progresses():
            renamed(progress.parts, old, new)
        # ends: the order its end came in, which says what of every machine's it reads (Progress.of).
        renamed(self._book.ends, old, new)
        # reached: the stage its own last stage event named.
        renamed(self._reached, old, new)
        # waits
        for wait in self.waits:
            if wait.machine == old:
                wait.machine = new
        # reports and failures: B2's rule and a machine's failed end read a failure's machine for what was said.
        self.reports[:] = [replace(each, machine=new) if each.machine == old else each for each in self.reports]
        self.failures[:] = [replace(each, machine=new) if each.machine == old else each for each in self.failures]
        # outcomes
        renamed(self.outcomes, old, new)
        # latest
        renamed(self.latest, old, new)
        # next: its NEXT STEPS lines, each kept by (machine, matter).
        lines = [((new if machine == old else machine, matter), line) for (machine, matter), line in self._next.items()]
        self._next.clear()
        self._next.update(lines)

    def _learn(self, machine: str | None) -> None:
        if machine is not None and machine not in self.machines:
            self.machines.append(machine)

    def _learn_in(self, stage: Stage | Step, machine: str | None) -> None:
        """A machine a stage's or a step's event names is the run's where the stage's work is each machine's."""
        if isinstance(stage, Stage) and stage.each_machine:
            self._learn(machine)

    def _where(self, machine: str | None) -> tuple[str | None, str | None]:
        """The stage and the step machine is at (None: the run): the last stage under way for it, in declared order,
        and in it the last step under way for it."""
        for key, progress in reversed(self.stages.items()):
            if progress.open_for(machine):
                steps = [step for step, found in progress.steps.items() if found.open_for(machine)]
                return key, (steps[-1] if steps else None)
        return None, None

    def _step_failed(self, stage: str, machine: str | None) -> bool:
        """Whether a step of the stage ended failed for machine (the part it reads), or with None for any machine."""
        for progress in self.stages[stage].steps.values():
            parts = progress.parts.values() if machine is None else [progress.of(machine)]
            if any(part is not None and part.outcome == "failed" for part in parts):
                return True
        return False

    def _failed(self, stage: str, machine: str | None) -> bool:
        """Whether a failure in the stage is already said for machine (None: for any machine)."""
        return any(
            failure.stage == stage and (machine is None or failure.machine in (machine, None))
            for failure in self.failures
        )

    @staticmethod
    def _at(wait: Wait, stage: str, step: str | None) -> bool:
        return wait.stage == stage and (step is None or wait.step == step)


def _ending(data: Mapping[str, object]) -> str | None:
    """How a stage's or a step's event ends it: None where it begins it."""
    outcome = data.get("outcome")
    if outcome is not None and outcome not in ENDS:
        raise ValueError(f"a stage or a step ends {', '.join(ENDS[:-1])} or {ENDS[-1]}, not {outcome!r}")
    return outcome  # type: ignore[return-value]


def _why(data: Mapping[str, object]) -> str:
    why = data.get("why", "")
    if not isinstance(why, str):
        raise TypeError("why a stage or a step ended is a str")
    return why
