"""aw logs at a controller's client (§16.11): the jobs the controller's LOGS lists, newest first, as aw logs lists a
computer's; one job's events as the lines its run said, page by page to where its events file ends; with --save, that
copy kept in this computer's logs folder (runs/textlog.py's); logs <job> --follow is remote.py's job.follow."""

from __future__ import annotations

import contextlib
import os
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, TYPE_CHECKING, Final

from claude_vm.control.client import remote, state, transport
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, Line

if TYPE_CHECKING:
    from claude_vm.fleet.paths import Home
    from claude_vm.runs.textlog import Held

LOGS: Final = "logs"
COLUMNS: Final = ("JOB", "STATE", "STARTED", "LENGTH", "COMMAND", "ASKED BY")
PAGES_MOST: Final = 4096
NONE: Final = "-"
FOR_ONE: Final = "error: {flag} is for one job: give its ID, as {command} lists the jobs"
ONE_OF: Final = (
    "error: {command}: --follow and --save are one at a time at a client of the controller {controller}: follow the"
    " job, then save its log, so nothing was asked of it"
)
EMPTY: Final = "No jobs on the controller {controller}."
UNREAD: Final = "error: the controller {controller} answered {command} in a form this aw does not read"
SAVED: Final = "A copy of job {id}'s log, as the controller {controller} holds it now, is kept at {path}"
UNSAVED: Final = "error: job {id}'s copy cannot be kept on this computer: {why}"
NO_FOLDER: Final = "LOG_DIR is empty, so this computer keeps no log"
LOST_LOST: Final = "error: the connection to the controller ended while job {id}'s log was read ({why}): read it again"
INTERRUPTED: Final = "{command}: interrupted"
OWN: Final = "This computer's own runs (each adoption and release it ran itself):"

Connect = Callable[[state.Controller, Path], transport.Session]


def asked(
    controller: state.Controller,
    control_dir: Path,
    values: Mapping[str, object],
    run: object,
    *,
    connect: Connect | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
) -> int:
    """aw logs with values asked of controller: the list, or one job's log printed on out, or with save kept here."""
    out, err = out or sys.stdout, err or sys.stderr
    job, save, follow = values.get(remote.JOB), values.get("save") is True, values.get("follow") is True
    command = Line(LOGS, {} if job is None else {remote.JOB: job}, host_flag="")
    if job is None and (follow or save):
        named = {"flag": "--follow" if follow else "--save", "command": Line(LOGS, host_flag="")}
        print(printer.said(FOR_ONE, named), file=err)
        return EXITS["refused"]
    if follow and save:
        print(printer.said(ONE_OF, {"command": command, "controller": controller.controller}), file=err)
        return EXITS["refused"]
    try:
        session = (connect or transport.connect)(controller, control_dir)
    except (KeyboardInterrupt, transport.Skewed, transport.Lost) as cause:
        return remote._unasked(cause, command, controller, err)
    try:
        if not isinstance(job, str):
            listed = session.call(LOGS, {})
            session.close()
            return _listed(listed, controller, out, err)
        lines, kept = _read(session, job, out if not save else None)
    except KeyboardInterrupt:
        session.end()
        print(printer.said(INTERRUPTED, {"command": command}), file=err)
        return EXITS["cancelled"]
    except transport.Answered as answered:
        session.close()
        print(remote.refusal(answered, command, controller, session), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        session.end()
        if not isinstance(job, str):
            print(remote._unreached(controller, lost), file=err)
            return EXITS["failed"]
        print(printer.said(LOST_LOST, {"id": job, "why": lost.why}), file=err)
        return EXITS["failed"]
    session.close()
    if kept is None:
        print(printer.said(UNREAD, {"controller": controller.controller, "command": command}), file=err)
        return EXITS["failed"]
    if save:
        return _saved(job, kept, lines, controller, run, out, err)
    return EXITS["done"]


def own(where: Home, out: IO[str] | None = None) -> None:
    """This computer's own runs (a deploy's adoption, a release: card L44d, review 700's L8) listed after the
    controller's jobs, under OWN, as aw logs lists a computer's; nothing where there are none."""
    from claude_vm.fleet import paths
    from claude_vm.runs import job as jobs
    from claude_vm.runs import listing

    out = out or sys.stdout
    rows: list[tuple[str, ...]] = [listing.COLUMNS]
    now = time.time()
    for job in jobs.listed(paths.jobs_dir(where)):
        state_, _ = listing._state(job)
        if state_ is not None:
            rows.append(listing._row(job, state_, now))
    if len(rows) == 1:
        return
    print(f"\n{OWN}", file=out)
    for line in listing._table(rows, listing._columns()):
        print(line, file=out)


def _listed(answer: object, controller: state.Controller, out: IO[str], err: IO[str]) -> int:
    from claude_vm.runs import listing
    from claude_vm.text import one_line

    found = answer.get("jobs") if isinstance(answer, dict) else None
    if not isinstance(found, list):
        command = Line(LOGS, host_flag="")
        print(printer.said(UNREAD, {"controller": controller.controller, "command": command}), file=err)
        return EXITS["failed"]
    rows: list[tuple[str, ...]] = [COLUMNS]
    now = time.time()
    for each in found:
        if isinstance(each, dict):
            rows.append(_row(each, now, one_line))
    if len(rows) == 1:
        print(printer.said(EMPTY, {"controller": controller.controller}), file=out)
        return EXITS["done"]
    for line in listing._table(rows, listing._columns()):
        print(line, file=out)
    return EXITS["done"]


def _row(each: Mapping[str, object], now: float, one_line: Callable[[object, int | None], str]) -> tuple[str, ...]:
    """One job of the controller's list as the list's columns say it, every string one line of plain text."""
    from claude_vm.runs import listing

    started, ended = listing._number(each.get("started")), listing._number(each.get("ended"))
    when = time.strftime(listing.CLOCK, time.localtime(started)) if started is not None else NONE
    state_ = one_line(each.get("state") or listing.UNREAD, 32)
    if started is not None and ended is not None:
        length = listing._length(ended - started)
    elif started is not None and state_ in ("admitted", "running", "cancelling"):
        length = listing._length(now - started)
    else:
        length = NONE
    device = each.get("device")
    return (
        one_line(each.get("id") or NONE, 32),
        state_,
        when,
        length,
        one_line(each.get("command") or each.get("kind") or NONE, 400),
        one_line(device, 64) if isinstance(device, str) and device else "the controller",
    )


def _read(session: transport.Session, job: str, out: IO[str] | None) -> tuple[list[str], Mapping[str, object] | None]:
    """job's events read page by page from its first, each said as its line: printed on out where given, else kept;
    the lines kept, and the last answer, None where one is not of LOGS's form."""
    lines: list[str] = []
    at, last = 0, None
    for _ in range(PAGES_MOST):
        answer = session.call(LOGS, {remote.JOB: job, "at": at})
        if not isinstance(answer, dict):
            return lines, None
        page, after = answer.get("events"), answer.get("at")
        if not isinstance(page, list) or not isinstance(after, int) or isinstance(after, bool) or after < at:
            return lines, None
        last = answer
        for each in page:
            line = line_of(each.get("event") if isinstance(each, dict) else None)
            if line is not None and out is not None:
                print(line, file=out, flush=True)
            elif line is not None:
                lines.append(line)
        if after == at:
            break
        at = after
    return lines, last


def line_of(event: object) -> str | None:
    """An event as its run said it: a line said on a stream as it is, any other as a run with -v says it
    (runs/live.py's streamed); None for one not of an event's form. Each string one line of plain text."""
    from claude_vm.control.job import drawn
    from claude_vm.runs import job as jobs
    from claude_vm.runs import live
    from claude_vm.text import one_line

    if not isinstance(event, dict):
        return None
    when, kind, machine, text, data = (event.get(name) for name in ("time", "kind", "machine", "text", "data"))
    if not isinstance(kind, str) or not isinstance(text, str) or not isinstance(data, dict):
        return None
    if machine is not None and not isinstance(machine, str):
        return None
    if kind == drawn.SAID and data.get("stream") in drawn.STREAMS:
        return one_line(text, None)
    moment = float(when) if isinstance(when, (int, float)) and not isinstance(when, bool) else 0.0
    clean = {one_line(str(key), None): value for key, value in data.items()}
    named = None if machine is None else one_line(machine, None)
    return live.streamed(jobs.Event(moment, one_line(kind, None), named, text, clean))


def _saved(
    job: str,
    kept: Mapping[str, object],
    lines: list[str],
    controller: state.Controller,
    run: object,
    out: IO[str],
    err: IO[str],
) -> int:
    """The lines read kept in this computer's logs folder, a file of their own, and where said."""
    from claude_vm.fleet import paths
    from claude_vm.runs import listing, textlog

    try:
        home = paths.home(listing.PROGRAM_ROOT, os.environ)
        folder = textlog.logs(home, run).folder
        if folder is None:
            raise ValueError(NO_FOLDER)
        started = listing._number(kept.get("started"))
        path = _write(textlog._kept(folder, home), folder, job, time.time() if started is None else started, lines)
    except (OSError, ValueError) as error:
        why = error.strerror if isinstance(error, OSError) and error.strerror else str(error).removeprefix("error: ")
        print(printer.said(UNSAVED, {"id": job, "why": why}), file=err)
        return EXITS["failed"]
    print(printer.said(SAVED, {"id": job, "controller": controller.controller, "path": str(path)}), file=out)
    return EXITS["done"]


def _write(held: Held, folder: Path, job: str, started: float, lines: list[str]) -> Path:
    """lines written to a new file of held's folder, named for the job's start and ID, 0600, never through a link."""
    from claude_vm.fleet import paths
    from claude_vm.runs import textlog

    data = "".join(f"{line}\n" for line in lines).encode()
    stamp = time.strftime(textlog.STAMP, time.localtime(started))
    try:
        for again in range(1, textlog.TRIES + 1):
            named = f"{stamp}-job-{job}{f'-{again}' if again > 1 else ''}.log"
            try:
                fd = os.open(named, textlog.OPENING, paths.FILE_MODE, dir_fd=held.fd)
            except FileExistsError:
                continue
            try:
                os.fchmod(fd, paths.FILE_MODE)
                textlog._whole(fd, memoryview(data))
                textlog._still(held, folder)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(named, dir_fd=held.fd)
                raise
            finally:
                os.close(fd)
            return held.path / named
        raise FileExistsError(f"no free name for job {job}'s copy in {folder}")
    finally:
        os.close(held.fd)
