"""The live view of a run: drawn from the events it emits, in the run's own process (§16.8).

`Live(job, declared, stream)` listens to the job's events (runs/job.py's emit), feeds each to the run's model
(runs/model.py) at its own clock, `time.monotonic()`, never the event's wall-clock time, and says the run as
runs/view.py draws it, in one of three ways, decided once at its start:

- At a terminal that can take the region (tui/live_region.py's can_draw): the frame, drawn on the stream through the
  one live region every live output shares (tui/live_region.py's LiveRegion), redrawn after each event and ten times a
  second for the spinner, the terminal's title saying where the run is; what is said above the region after each event
  (each report whole, each failure, each wait for you as it opens, its page on a line of its own); what a flow hands
  the terminal's seam (hand: a line said above whole, and the few words the region's line says of its machine's next
  wait for you, GitHub's code among them, which no event, record or log holds); and while it draws, standard error said
  above the region too, line by line, so that a line the run says there (runs/attached.py's `stopping` at a Ctrl-C, a
  warning) never lands inside it.
- Where the stream is no terminal: what is said above, and a line as each step and stage ends (View.ended_lines);
  where it is the run's own text log, a detached run's, what is said above is not, nor under -v each event: each
  event is there as its line already.
- With any -v (cli/before.py's RunWords' verbosity): each event as one line, as it comes, and nothing drawn
  any -v gives the stream.

At the run's own end (the `end` event with no machine, which runs/attached.py emits last), the region goes, the echo
comes back, and the summary is printed with NEXT STEPS after it, whole, in the block every run ends with (text.banner);
with -v, NEXT STEPS alone. The terminal keeps what it has not read at a Ctrl-C (NOFLSH) until they are said, and then
has its settings exactly as found (tui/live_region.py's finish(kept=True) and release). A wait for you that begins rings
the terminal's bell, and so does the end. Once the run's `Context.cancelled` is set (C4's first Ctrl-C, which emits no
event), the model is told at the next event or the next frame (`Run.cancel`), so the footer says the run is stopping. An
event the model refuses (an undeclared step, a malformed end) is said in one line on standard error and left out, and
the run goes on: the record has already kept what it keeps of it, and the listeners after this one still hear it (review
C8.md 6).

Nothing here writes an escape sequence or reads the terminal itself: the region, the palette and the title are tui/'s,
the terminal's echo the region's (tests/unit/test_aw_live.py holds every module of runs/ to that by a scan). The model's
machines are the job's own (`job.json`'s `machines`), by identity, the key every event of a machine names, each with the
name a person chose where the caller gives it (`names`, and for a VM the run made and joined, `job.json`'s `names`):
the view says a machine by its name, which an event's `name` also tells the model, in the frame, in the line of an
event it refused and in each line under -v alike, never by its key, a stand-in or an identity, where a name is known
(the model's for the key, a join's by the stand-in it joins, else the event's own), nor says a join's text, the
stand-in it joins. A machine the run is making, which has no identity yet, is keyed by its stand-in, drawn by its name
from its first event (or from `job.json`'s `making`, where the view is made after it), and its join to its identity
changes nothing drawn: one row, before and after. A Live is made in the run's
thread, which alone may take SIGWINCH for the region, and once a job: a second view of it is refused (RuntimeError), the
first keeping it, and the job hands the one view every event from then on.

What the view says in the run's thread - each event's lines, standard error's lines above the region - is said whole,
with a Ctrl-C, a SIGTERM, a SIGHUP, a Ctrl-Z and a Ctrl-\\ held off meanwhile and delivered once it is said
(tui/live_region.py's uninterrupted, which holds each of the region's writes and its count too): the ladder
(runs/attached.py) raises from its handler wherever the run's thread is, and a frame drawn but not counted, or a line
counted as said but not written, would leave a frame's remains above the summary, wipe lines said above it, or lose one.
A stream whose reader has gone (`aw … | head -1`) is written no more; one whose pipe is broken is pointed at /dev/null,
so that Python's flush at the process's exit writes what it still holds there and the run ends with its own status,
never Python's 120.

A question at the run's terminal (runs/ask.py) finds the run's view by the job its Context carries,
`Live.of(context.job)` (None for a run with no view), and asks inside `with view.aside(question):`, which steps the
region aside as it does for a prompt (erased and paused, the echo on; after, the echo off and the region back half a
second later, so questions one after another show no frame between them). What the view would say meanwhile - its lines
above the region, standard error's lines it says above the region, and the line of an event it refused - is kept, each
with its stream, and said once the question ends, however it ends, in the order it came, so that nothing lands inside
the question; while it is up the terminal's title says the run waits for you, and the wait it opens rings the bell only
where the person has had nothing to answer for QUIET_SECONDS, as a prompt does, and is not said above again: the
question is on the screen.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import threading
import time
import weakref
from collections.abc import Callable, Iterator, Mapping
from typing import IO, NoReturn, Protocol, override

from claude_vm.runs import job as jobs
from claude_vm.runs import model
from claude_vm.runs.stages import Declared
from claude_vm.runs.view import View
from claude_vm.text import banner, one_line
from claude_vm.tui import live_region, screen

# The three ways a run is said: the region, a line as each step ends, and each event as a line (any -v).
LIVE, LINES, STREAM = "live", "lines", "stream"
# What is printed above where the stream has no width of its own: run/parts.py's terminal_width.
WIDTH = 100
# NEXT STEPS' block: its title, and its colour, the palette's yellow (run/next_steps.py says bright yellow,
# which tui/screen.py's palette has not; a colour is the palette's, never one of this module's own).
NEXT_STEPS = "NEXT STEPS"
NEXT_STEPS_STYLE = "y"
# What is said of an event the model refused, on standard error.
REFUSED = "aw: the live view left out an event it could not take ({event}): {error}"
# What a second view of a job is refused with.
TWICE = "job {job} has its live view already: a run is drawn by one view, made once"
# A question's wait rings the bell only where the person has had nothing to answer for this long, since the view began
# or the last bell or answer: they may have looked away.
QUIET_SECONDS = 10.0

# The view of each job of this process's that has one, by the job's folder (as runs/job.py keys the jobs it holds), for
# as long as the job hands it its events.
_VIEWS: weakref.WeakValueDictionary[str, Live] = weakref.WeakValueDictionary()


def _the_log(job: jobs.Job, stream: IO[str]) -> bool:
    """Whether stream writes into the job's own text log, as a detached run's standard output does: each event is
    there as its line already (runs/textlog.py), so the view says none of them again."""
    from claude_vm.runs import textlog

    log = textlog.of(job)
    held = None if log is None else log.fd
    if held is None:
        return False
    try:
        mine, its = os.fstat(stream.fileno()), os.fstat(held)
    except (OSError, ValueError, AttributeError, io.UnsupportedOperation):
        return False
    return (mine.st_dev, mine.st_ino) == (its.st_dev, its.st_ino)


def _key(job: jobs.Job) -> str:
    return os.path.realpath(job.folder)


class Cancelled(Protocol):
    """What says the run is stopping: the run's Context.cancelled (runs/attached.py)."""

    def is_set(self) -> bool: ...


def _to_null(stream: IO[str]) -> None:
    """stream's descriptor pointed at /dev/null, once its reader has gone (a broken pipe): what the stream still holds
    goes there at Python's flush at exit, which then succeeds, as Python's documentation has it (the signal module's
    note on SIGPIPE). The descriptor keeps the flag it had: a child that inherits the run's standard output inherits
    /dev/null, and one that does not is never handed it (tests/unit/test_aw_children.py's scan holds that). A stream
    with no descriptor of its own is left as it is."""
    with contextlib.suppress(OSError, ValueError, AttributeError, io.UnsupportedOperation):
        fd = stream.fileno()
        null = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(null, fd, inheritable=os.get_inheritable(fd))
        finally:
            os.close(null)


class Display:
    """What the live region asks of a display (tui/live_region.py), as status/engine.py's Display gives it: a lock, a
    display() that writes a line to the run's stream, or to standard error as the run found it, and the two prompt
    methods, which the region wraps to step aside. No question is asked here: a run's questions are runs/ask.py's
    (C11). Nothing goes to a log: the run's text log is a listener of its own (C12). A stream that has gone never fails
    the run: once a write or a flush there fails, nothing more is written there, and where its pipe is broken (a reader
    that left early, `| head -1`) its descriptor is pointed at /dev/null (_to_null)."""

    def __init__(self, stream: IO[str], errors: IO[str]) -> None:
        self._lock = threading.RLock()
        self._stream = stream
        self._errors = errors
        self._gone: list[IO[str]] = []

    def display(
        self,
        msg: str,
        color: str | None = None,
        stderr: bool = False,
        screen_only: bool = False,
        log_only: bool = False,
        newline: bool = True,
        caplevel: int | None = None,
    ) -> None:
        if log_only:
            return
        out = self._errors if stderr else self._stream
        if any(out is gone for gone in self._gone):
            return
        try:
            out.write(msg + ("\n" if newline else ""))
            out.flush()
        except (OSError, ValueError) as error:
            self._gone.append(out)
            if isinstance(error, BrokenPipeError):
                _to_null(out)

    def prompt_until(self, *args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("a run asks its questions through runs/ask.py, which steps the region aside")

    do_var_prompt = prompt_until


class _Above(io.TextIOBase):
    """Standard error while the region is drawn: each whole line written is said above the region by the view (said),
    as the view says its own lines: kept while a question is up and said once it ends, and otherwise through the
    display the region wraps, which erases the region, writes the line to standard error as the run found it, and draws
    the region again, the interrupts held off till it is said (live_region.uninterrupted); a part of a line waits for
    its end, or for the region's (rest)."""

    def __init__(self, display: Display, real: IO[str], said: Callable[[list[tuple[str, str]]], None]) -> None:
        super().__init__()
        self._display = display
        self._real = real
        self._said = said
        self._partial = ""

    @property
    @override
    def encoding(self) -> str:  # §16.8  # pyrefly: ignore[bad-override]
        return getattr(self._real, "encoding", "utf-8")

    @override
    def writable(self) -> bool:
        return True

    @override
    def isatty(self) -> bool:
        return self._real.isatty()

    @override
    def fileno(self) -> int:
        return self._real.fileno()

    @override
    def write(self, text: str) -> int:
        with live_region.uninterrupted(), self._display._lock:
            lines = (self._partial + text).split("\n")
            self._partial = lines.pop()
            if lines:
                self._said([(line, line) for line in lines])
        return len(text)

    @override
    def flush(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            self._real.flush()

    def rest(self) -> str:
        """What was written after the last whole line, taken."""
        with self._display._lock:
            rest, self._partial = self._partial, ""
        return rest


def hand(job: jobs.Job, machine: str | None, line: str, doing: str) -> bool:
    """The terminal's seam: where job's view draws a region, line said above it whole, as a report of machine's, and
    doing the words its line says of machine's next wait for you, and True; else nothing, and False (the caller says
    line as it would with no region). Neither is an event: no record, log or agent hears them."""
    view = Live.of(job)
    if view is None or view.mode != LIVE or view.ended:
        return False
    view.hand(machine, line, doing)
    return True


def _color_on() -> bool:
    return not os.environ.get("NO_COLOR")


def _text(event: jobs.Event) -> str:
    """What is said of an event's text: none of a join's, which is a key (the stand-in it joins), never a person's."""
    return "" if event.kind == "join" else event.text


def streamed(event: jobs.Event, name: str | None = None) -> str:
    """An event as one line, for a run with any -v: its kind and its machine, said by name (the view gives the name it
    keeps for the event's key; else the key), its text, and what it carries, each value on the same line
    (text.one_line, never cut)."""
    head = event.kind if event.machine is None else f"{event.kind} {name or event.machine}"
    text = _text(event)
    said = [f"{head}: {one_line(text, None)}" if text else head]
    for field, value in event.data.items():
        shown = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        said.append(f"{field}={one_line(shown, None)}")
    return " · ".join(said)


class Live:
    """The live view of one run: made in the run's thread once its job exists, once for the job (a second is
    RuntimeError), it hears every event the job emits from then on and ends with the run's own end. stream is where the
    run is said (standard output by default); verbosity the run's -v count; cancelled the run's Context.cancelled; names
    the name a person chose for each of the job's machines, by identity; title, host and check what the view's header
    says (runs/view.py); clock the view's own, time.monotonic by default, never the events' wall-clock time."""

    @staticmethod
    def of(job: jobs.Job) -> Live | None:
        """The view drawing job's run, the one a question at the run's terminal steps aside (aside()); None where the
        run has none."""
        return _VIEWS.get(_key(job))

    def __init__(
        self,
        job: jobs.Job,
        declared: Declared,
        stream: IO[str] | None = None,
        *,
        verbosity: int = 0,
        cancelled: Cancelled | None = None,
        names: Mapping[str, str] | None = None,
        title: str | None = None,
        host: str = "",
        check: bool = False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not isinstance(declared, Declared):
            raise TypeError("a live view draws a run of a Declared")
        if isinstance(verbosity, bool) or not isinstance(verbosity, int) or verbosity < 0:
            raise ValueError("a run's verbosity is a count of -v, 0 or more")
        # Before anything is taken: a second view would save the terminal's settings with the first's echo off and put
        # those back last, and leave its standard error the first's writer.
        key = _key(job)
        if key in _VIEWS:
            raise RuntimeError(TWICE.format(job=job.id))
        record = job.read()
        machines = jobs.as_list(record.get("machines"))
        making = jobs.as_mapping(record.get("making"))
        started = record.get("started")
        self.job = job
        self._stream = stream if stream is not None else sys.stdout
        self._errors = sys.stderr
        self._clock = clock
        self._cancelled = cancelled
        named = dict(names or {})
        # A machine made by an earlier part of the run, joined, by its identity with its name (job.json's `names`).
        named = {**{str(key): str(name) for key, name in jobs.as_mapping(record.get("names")).items()}, **named}
        given = {str(machine): named.get(str(machine)) for machine in machines}
        # A machine the run is making with no identity yet, by its stand-in, with its name (job.json's `making`).
        given.update({str(stand): str(name) for stand, name in making.items()})
        self.run = model.Run(declared, clock(), given)
        self.view = View(
            self.run,
            started_at=float(started) if isinstance(started, (int, float)) else time.time(),
            title=title,
            log=str(record.get("log") or ""),
            host=host,
            check=check,
        )
        self.mode = STREAM if verbosity else LIVE if live_region.can_draw(self._stream) else LINES
        self.into_log = _the_log(job, self._stream)
        self.display = Display(self._stream, self._errors)
        # The region, on the stream given (tui/live_region.py's Output would draw on sys.stdout): with no frame, where
        # the run is not drawn, it only wraps the display, which then prints as it is.
        drawn = self.mode == LIVE
        self.color = drawn and _color_on()
        self.region = live_region.LiveRegion(self.display, frame=self._frame if drawn else None, stream=self._stream)
        self.ended = False
        self._above: _Above | None = None
        # A question up (aside), what this view would have said meanwhile, each line as (coloured, plain, whether to
        # standard error) in the order it came, and when the person last had something to answer: the start, a bell,
        # an answer.
        self._asking = False
        self._held: list[tuple[str, str, bool]] = []
        self._attended = clock()
        job.listen(self._heard)
        # The job's view from the moment it listens: one that fails before has taken nothing, and may be made again.
        _VIEWS[key] = self
        self.region.start()
        if drawn:
            self._above = _Above(self.display, self._errors, self._complained)
            sys.stderr = self._above
            self.region.redraw()
            self.region.spin()

    # --- what it reads ------------------------------------------------------------------------------------------
    def _width(self) -> int:
        """The stream's width, for what is said above the region and the summary: WIDTH where it is no terminal."""
        try:
            return os.get_terminal_size(self._stream.fileno()).columns
        except (OSError, ValueError, AttributeError, io.UnsupportedOperation):
            return WIDTH

    def _look(self, now: float) -> None:
        """The model told once that a person stopped the run, as soon as this view sees it."""
        cancelled = self._cancelled
        if cancelled is not None and cancelled.is_set() and self.run.stopping is None and self.run.ended is None:
            self.run.cancel(now)

    def _frame(self, cols: int, rows: int, glyph: str) -> list[str]:
        """The region's lines, as the region asks for them, under the display's lock: the view's frame now, and the
        terminal's title."""
        now = self._clock()
        self._look(now)
        self.region.title(self.view.title_text(now))
        return self.view.frame(now, cols, rows, glyph, self.color)

    def _print(self, lines: list[tuple[str, str]], *, stderr: bool = False) -> None:
        """Lines of the run's own, (coloured, plain) each, above the region where it is drawn, on the stream or on
        standard error: coloured where the palette is on; kept while a question is up, with the stream each goes to, and
        said once it ends, in the order they came (aside), so that nothing lands on the question's line."""
        if self._asking:
            self._held.extend((coloured, plain, stderr) for coloured, plain in lines)
            return
        for coloured, plain in lines:
            self.display.display(coloured if self.color else plain, stderr=stderr)

    def _complained(self, lines: list[tuple[str, str]]) -> None:
        """Standard error's whole lines while the region is drawn (_Above), said as the view's own are."""
        self._print(lines, stderr=True)

    def _said_held(self) -> None:
        """What was kept while a question was up, said now, each line to its stream, in the order it came."""
        held = self._held
        self._held = []
        for coloured, plain, stderr in held:
            self._print([(coloured, plain)], stderr=stderr)

    # --- each event ---------------------------------------------------------------------------------------------
    def _name(self, event: jobs.Event) -> str | None:
        """The name the view says event's machine by, as the frame says it, read before the model is fed it: the
        model's for its key (a join's, by the stand-in it joins, whose name the identity takes), else the `name` the
        event carries (a machine's first event), else the key where no name is known; None for the whole run."""
        machine = event.machine
        if machine is None:
            return None
        for key in (machine, event.text) if event.kind == "join" else (machine,):
            if key in self.run.names:
                return self.run.names[key]
        name = event.data.get("name")
        return name if isinstance(name, str) and name else machine

    def _heard(self, event: jobs.Event) -> None:
        """One event of the run, as the job hands it: fed to the model, and said as this view says a run, whole: a
        signal that comes meanwhile is delivered once it is said (live_region.uninterrupted), so that no line the view
        has counted as said is lost to the ladder's end at once."""
        if self.ended:
            return
        with live_region.uninterrupted(), self.display._lock:
            now = self._clock()
            self._look(now)
            name = self._name(event)
            if self.mode == STREAM and not self.into_log:
                line = streamed(event, name)
                self._print([(line, line)])
            waited = self.run.waiting_for_you()
            try:
                self.run.feed(event, now)
            except (ValueError, TypeError) as error:
                said = f"{event.kind} {name or 'the run'}: {_text(event)}"
                refused = REFUSED.format(event=one_line(said, None), error=one_line(str(error), None))
                self._print([(refused, refused)], stderr=True)
            if self.mode != STREAM and not self.into_log:
                self._print(self.view.above(self._width(), self.color, waits=self.mode == LIVE))
            ending = event.kind == "end" and event.machine is None
            if self.mode == LINES:
                self._print([(line, line) for line in self.view.ended_lines(now)])
            elif self.mode == LIVE and not ending:
                self.region.redraw()
                if self._asking:
                    # No frame while a question is up: the title alone says the run waits for you.
                    self.region.title(self.view.title_text(now))
            if not waited and self.run.waiting_for_you() and (not self._asking or self._looked_away(now)):
                self._attended = now
                self.region.bell()
            if ending:
                self._end(now)

    def hand(self, machine: str | None, line: str, doing: str) -> None:
        """hand's line said above the region, kept while a question is up, and doing given the view for the region."""
        with live_region.uninterrupted(), self.display._lock:
            self._print(self.view.hand(machine, line, doing, self._width(), self.color))
            self.region.redraw()

    def _looked_away(self, now: float) -> bool:
        """Whether the person has had nothing to answer for QUIET_SECONDS: since the view began, the last bell or the
        last answer."""
        return now - self._attended >= QUIET_SECONDS

    # --- a question -------------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def aside(self, question: str | None = None) -> Iterator[None]:
        """The region out of the way of a question asked inside, as the region steps aside for a prompt
        (tui/live_region.py's LiveRegion.aside): erased and paused, the echo on; after, the echo off again and the
        region drawn once the run has worked half a second more. What this view would say meanwhile, standard error's
        lines and a refused event's among it, is kept, so that nothing lands inside the question, and said once it ends,
        however it ends, each line to its stream in the order it came; the answer is the person's time
        (QUIET_SECONDS). Where the run is not drawn, the region does not move, and lines are kept all the same. Nothing
        once the run has ended, and nothing more for a question asked inside another. The wait question opens is not
        said above. A question finds the view by its Context's job: Live.of(context.job)."""
        if self.ended or self._asking:
            yield
            return
        with self.display._lock:
            self._asking = True
            self.view.asking(question)
        try:
            with self.region.aside():
                yield
        finally:
            with live_region.uninterrupted(), self.display._lock:
                self._asking = False
                self.view.asking(None)
                self._attended = self._clock()
                self._said_held()

    # --- the end ------------------------------------------------------------------------------------------------
    def close(self, kept: bool = False) -> None:
        """The region gone, the echo back and standard error the run's own again; what was written to it after its
        last whole line written there now. With kept, the terminal's NOFLSH kept on, which the region's release() puts
        back. Nothing more is drawn: the run's end does it, and a second call does nothing."""
        self.region.finish(kept=kept)
        above, self._above = self._above, None
        if above is None:
            return
        if sys.stderr is above:
            sys.stderr = self._errors
        rest = above.rest()
        if rest:
            self.display.display(rest, stderr=True, newline=False)

    def _end(self, now: float) -> None:
        """The run's end: the title, the region gone, the summary and NEXT STEPS after it, and the bell; with -v, NEXT
        STEPS alone. The terminal keeps what it has not read at a Ctrl-C (NOFLSH) until they are said, then has its
        settings exactly as found (the region's release)."""
        self.ended = True
        # A question the run's end cut short (a second Ctrl-C ends the run where the question still waits): what it
        # kept is said now, before the summary, which is never kept.
        self._asking = False
        self._said_held()
        if self.mode == LIVE:
            self.region.title(self.view.title_text(now))
        self.close(kept=True)
        try:
            if self.mode != STREAM:
                width = self._width()
                summary = self.view.summary(now, width, self.color)
                plain = self.view.summary(now, width, False)
                self._print([("", ""), *zip(summary, plain, strict=True)])
            steps = self.run.next_steps()
            if steps:
                block = banner(steps, NEXT_STEPS).split("\n")
                self._print([(screen.render([(line, NEXT_STEPS_STYLE)], self.color), line) for line in block])
            self.region.bell()
        finally:
            self.region.release()
