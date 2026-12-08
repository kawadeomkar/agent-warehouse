"""aw cancel: a job stopped by its ID from any terminal, as Ctrl-C stops it at its own (engine.md §16.8).

`cancel` is the handler words.py's row of cancel names. Standard library only at import, with the job's reader, the
fleet's paths and record, the printer of a command and text; it takes no lock.
"""

from __future__ import annotations

import _signal  # pyrefly: ignore[missing-import]
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

from claude_vm.runs import job as jobs
from claude_vm.runs import listing
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS
from claude_vm.text import one_line, plain_text

GRACE = 30
SETTLE = 5
POLL = 0.2
BY = "cancel"
RUNNING = ("running", "cancelling")

STOPPING = (
    "Stopping job {id} as Ctrl-C stops it at its terminal: what it started has {grace} s to end, then it is ended."
)
ALREADY = "Job {id} is stopping already: its second Ctrl-C ends it now, with everything it started."
AGAIN = (
    "aw: job {id} did not end within {wait} s of its Ctrl-C: it is sent a second, which ends it now, as Ctrl-C again"
    " does"
)
KILLED = (
    "aw: job {id} did not end within {settle} s of its second Ctrl-C: it is ended now, with everything it started"
    " (SIGKILL)"
)
CLOSING = (
    "aw: job {id} has written its end but still holds its lock {wait} s after its Ctrl-C: it is ended now, with"
    " everything it started (SIGKILL)"
)
STILL_HELD = "error: job {id} still holds its lock {settle} s after its SIGKILL: pid {pid} is no process of its run's"
# §16.8
NAMED = "{id} ({command}, {starter})"
STARTERS = {"terminal": "started at a terminal", "detach": "started detached", "mcp": "started by an agents' server"}
UNKNOWN = "its starter not known"
UNSEEN = "warning: the processes under job {id}'s run cannot be read ({why}): if it must be ended, what left it is not"


def _why(error: OSError) -> str:
    return plain_text(error.strerror or str(error))


def _held(job: jobs.Job) -> bool:
    try:
        return jobs.lock_held(job)
    except OSError as error:
        raise listing.Refused(f"error: job {job.id}'s lock cannot be read ({_why(error)}): it is not stopped") from None


def _state(job: jobs.Job) -> str | None:
    try:
        return jobs.state(job)
    except OSError as error:
        raise listing.Refused(f"error: job {job.id}'s lock cannot be read ({_why(error)}): it is not stopped") from None


def _terminal() -> str | None:
    for fd in (0, 1, 2):
        try:
            return os.ttyname(fd)
        except OSError:
            continue
    return None


def _said(job: jobs.Job, state: str | None) -> str:
    if state == "lost":
        return jobs.LOST.format(id=job.id)
    found = job.read()
    status = found.get("exit")
    tail = f", exit {status}" if isinstance(status, int) and not isinstance(status, bool) else ""
    return f"Job {job.id} {state or 'gone'}{tail}."


class _Nothing(Exception):
    """A sentence said on standard output, ending cancel with nothing to stop: exit done."""


def _one(jobs_dir: Path) -> jobs.Job:
    running = [each for each in jobs.listed(jobs_dir) if _state(each) in RUNNING]
    if len(running) == 1:
        return running[0]
    if not running:
        raise _Nothing(f"No job runs in {plain_text(str(jobs_dir))}.")
    lines = [f"error: {len(running)} jobs run, and cancel stops one: name it"]
    for each in running:
        command = one_line(each.read().get("command") or "-", None)
        lines.append(f"  {command}: {printer.line('cancel', {'job': each.id}, refused=False)}")
    raise listing.Refused("\n".join(lines))


def _named(jobs_dir: Path, job_id: str) -> jobs.Job:
    try:
        found = jobs.find(jobs_dir, job_id)
    except OSError as error:
        raise listing.Refused(f"error: job {job_id} cannot be read: {_why(error)}") from None
    if found is None:
        raise listing.Refused(_no_such(job_id, jobs_dir))
    return found


def _no_such(job_id: str, jobs_dir: Path) -> str:
    listed = printer.line("logs", {}, refused=False)
    return f"error: there is no job {job_id} in {plain_text(str(jobs_dir))}: {listed} lists the jobs"


def _usable(pid: object) -> bool:
    return isinstance(pid, int) and not isinstance(pid, bool) and pid > 1


def _recorded(job: jobs.Job, jobs_dir: Path) -> tuple[jobs.Record, dict[str, object]]:
    stop: dict[str, object] = {"by": BY, "at": time.time(), "terminal": _terminal(), "pid": os.getpid()}

    def change(record: jobs.Record) -> jobs.Record:
        if record.get("stop") or record.get("outcome") in jobs.OUTCOMES or not _usable(record.get("pid")):
            return record
        return {**record, "stop": stop} if jobs.lock_held(job) else record

    try:
        return job._change(change), stop
    except jobs.Gone as gone:
        if _state(job) is None:
            raise listing.Refused(_no_such(job.id, jobs_dir)) from None
        damaged = f"error: job {job.id}'s record cannot be read, so its run is not stopped: {plain_text(str(gone))}"
        raise listing.Refused(damaged) from None
    except OSError as error:
        raise listing.Refused(f"error: job {job.id}'s stop cannot be recorded: {_why(error)}") from None


def _withdrawn(job: jobs.Job, stop: dict[str, object]) -> None:
    try:
        job._change(lambda record: {**record, "stop": None} if record.get("stop") == stop else record)
    except (jobs.Gone, OSError):
        return


def _not_stopped(job: jobs.Job, jobs_dir: Path) -> int:
    state = _state(job)
    if state is None:
        raise listing.Refused(_no_such(job.id, jobs_dir))
    if state == "lost":
        print(jobs.LOST.format(id=job.id))
        return EXITS["done"]
    if state not in RUNNING:
        print(f"Job {job.id} has ended already: {state}.")
        return EXITS["done"]
    raise listing.Refused(f"error: job {job.id}'s record names no process to stop")


def _send(job: jobs.Job, pid: int, signum: int) -> None:
    try:
        group = os.getpgid(pid)
        if group == pid and group != os.getpgrp():
            os.killpg(pid, signum)
        else:
            os.kill(pid, signum)
    except ProcessLookupError:
        return
    except PermissionError as error:
        raise listing.Refused(f"error: job {job.id}'s run, pid {pid}, cannot be signalled: {_why(error)}") from None


def _killed(job: jobs.Job, pid: int, remembered: dict[int, str]) -> None:
    from claude_vm import proc
    from claude_vm.runs import children

    held = _signal.pthread_sigmask(signal.SIG_BLOCK, ())
    try:
        _signal.pthread_sigmask(signal.SIG_BLOCK, (*proc.HELD, signal.SIGQUIT))
        try:
            os.kill(pid, signal.SIGSTOP)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            marked = (children.MARKER, job.id)
            proc.end_under(
                pid, remembered, signal.SIGKILL, blind=lambda why: print(why, file=sys.stderr), marked=marked
            )
        finally:
            _send(job, pid, signal.SIGKILL)
    finally:
        _signal.pthread_sigmask(signal.SIG_SETMASK, held)


def _freed(job: jobs.Job, within: float) -> bool:
    end = time.monotonic() + within
    while _held(job):
        if time.monotonic() >= end:
            return False
        time.sleep(POLL)
    return True


def _named_by(record: jobs.Record, job: jobs.Job) -> str:
    """The job as a bare cancel's line says it: its ID, its command and what started it."""
    starter = record.get("starter")
    kind = starter.get("kind") if isinstance(starter, dict) else None
    started = STARTERS.get(kind, UNKNOWN) if isinstance(kind, str) else UNKNOWN
    command = record.get("command")
    said = one_line(command, None) if isinstance(command, str) and command else "-"
    return NAMED.format(id=job.id, command=said, starter=started)


def _stopped(job: jobs.Job, jobs_dir: Path, *, bare: bool = False) -> int:
    from claude_vm import proc

    record, stop = _recorded(job, jobs_dir)
    ours = record.get("stop") == stop
    if not ours and (
        not record.get("stop") or record.get("outcome") in jobs.OUTCOMES or not _usable(record.get("pid"))
    ):
        return _not_stopped(job, jobs_dir)
    pid = record["pid"]
    assert isinstance(pid, int)
    try:
        remembered: dict[int, str] = proc.snapshot(pid)
    except proc.Blind as error:
        print(UNSEEN.format(id=job.id, why=_why(error)), file=sys.stderr)
        remembered = {}
    if _state(job) not in RUNNING:
        return _not_stopped(job, jobs_dir)
    try:
        _send(job, pid, signal.SIGINT)
    except listing.Refused:
        if ours:
            _withdrawn(job, stop)
        raise
    said = _named_by(record, job) if bare else job.id
    print((STOPPING if ours else ALREADY).format(id=said, grace=GRACE), file=sys.stderr, flush=True)
    if _freed(job, GRACE + SETTLE):
        print(_said(job, _state(job)))
        return EXITS["done"]
    if _state(job) in RUNNING:
        print(AGAIN.format(id=job.id, wait=GRACE + SETTLE), file=sys.stderr, flush=True)
        _send(job, pid, signal.SIGINT)
        killed = KILLED.format(id=job.id, settle=SETTLE)
    else:
        killed = CLOSING.format(id=job.id, wait=GRACE + 2 * SETTLE)
    if _freed(job, SETTLE):
        print(_said(job, _state(job)))
        return EXITS["done"]
    if _held(job):
        print(killed, file=sys.stderr, flush=True)
        _killed(job, pid, remembered)
    if not _freed(job, SETTLE):
        print(STILL_HELD.format(id=job.id, settle=SETTLE, pid=pid), file=sys.stderr)
        return EXITS["failed"]
    print(_said(job, _state(job)))
    return EXITS["done"]


def cancel(run: Any, *, job: str | None = None) -> int:
    """aw cancel and aw cancel <job>: the exit status."""
    try:
        jobs_dir = listing.fleet_jobs()
        found = _one(jobs_dir) if job is None else _named(jobs_dir, job)
        if _state(found) not in RUNNING:
            return _not_stopped(found, jobs_dir)
        try:
            return _stopped(found, jobs_dir, bare=job is None)
        except KeyboardInterrupt:
            sys.stdout.flush()
            follow = printer.line("logs", {"job": found.id, "follow": True}, refused=False)
            print(f"\nStopped waiting for job {found.id}: it is stopping. Follow it: {follow}", file=sys.stderr)
            return EXITS["cancelled"]
    except _Nothing as nothing:
        print(str(nothing))
        return EXITS["done"]
    except listing.Refused as refused:
        print(str(refused), file=sys.stderr)
        return EXITS["refused"]
