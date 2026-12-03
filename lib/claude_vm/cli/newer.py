"""aw install --newer in the installed program (cards H15 and H15a; docs/architecture/engine.md §16.3): a read answered
before any run, so with no lock, no job and no log, its children started by runs/children.py's start_read and waited
for. A Ctrl-C ends the child that runs with its tree and exits 130; a SIGTERM, a SIGHUP or a SIGQUIT is taken as a
Ctrl-C is, then the process dies of it, as a run does (runs/attached.py)."""

from __future__ import annotations

import contextlib
import os
import signal
import sys
from collections.abc import Mapping
from pathlib import Path
from types import FrameType
from typing import Protocol

from claude_vm.cli import install, release
from claude_vm.schema.words import EXITS

OUTSIDE = (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
HELD = {signal.SIGINT, *OUTSIDE}


class _Started(Protocol):
    """What _end reads of the read children.start_read started: named so, since a child is started by children.py
    alone (test_aw_children.py's scan)."""

    pid: int
    returncode: int | None


class Signalled(BaseException):
    """One of OUTSIDE, come while --newer read."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def answered(source: str, running: str, root: Path, cwd: Path, environ: Mapping[str, str]) -> int:
    """The newest release of source above running, its tags listed in root, and the interpreter as uv knows it, asked
    in cwd, each said in one line, nothing changed: done where both were read, refused where either was not, cancelled
    at a Ctrl-C; at one of OUTSIDE that this process does not ignore, the process dies of it."""
    taken = [each for each in OUTSIDE if signal.getsignal(each) == signal.SIG_DFL]
    for each in taken:
        signal.signal(each, _raised)
    died = None
    try:
        status = _answered(source, running, root, cwd, environ)
    except KeyboardInterrupt:
        status = EXITS["cancelled"]
    except Signalled as signalled:
        died, status = signalled.signum, 128 + signalled.signum
    finally:
        for each in taken:
            signal.signal(each, signal.SIG_DFL)
    if died is not None:
        _die_of(died)
    return status


def _answered(source: str, running: str, root: Path, cwd: Path, environ: Mapping[str, str]) -> int:
    step = f"The releases of {source}: git ls-remote"
    listed, tags = _read([*install.LS_REMOTE, "--", source], root, environ, step)
    if listed:
        print(install.release_line(install.tags_listed(tags), running, source))
    else:
        print(f"error: {tags}", file=sys.stderr)
    read, sentence = interpreter(environ, cwd)
    print(sentence, file=sys.stdout if read else sys.stderr)
    return EXITS["done"] if listed and read else EXITS["refused"]


def interpreter(environ: Mapping[str, str], cwd: Path) -> tuple[bool, str]:
    """--newer's line of the interpreter, from uv python find 3.14 and uv python list 3.14 --output-format json, run
    in cwd, which need no network; with whether uv answered so, its refusal where it did not."""
    answers = []
    for asked in (("find", install.MANAGED_PYTHON), ("list", install.MANAGED_PYTHON, "--output-format", "json")):
        argv = ["uv", "python", *asked]
        read, answer = _read(argv, cwd, environ, " ".join(argv))
        if not read:
            return False, f"error: {answer}"
        answers.append(answer)
    try:
        return True, install.interpreter_line(answers[0].strip(), answers[1], cwd)
    except ValueError as error:
        return False, f"error: {error}."


def _read(argv: list[str], cwd: Path, environ: Mapping[str, str], step: str) -> tuple[bool, str]:
    """argv's standard output, run in cwd with environ cleaned (children.start_read), within release.SECONDS, its tree
    ended where it does not end in time, at a Ctrl-C or at one of OUTSIDE; else the sentence that begins with step."""
    import subprocess

    from claude_vm.runs import children

    held = signal.pthread_sigmask(signal.SIG_BLOCK, HELD)
    try:
        process = children.start_read(argv, release.cleaned(environ), cwd)
    except BaseException as error:
        signal.pthread_sigmask(signal.SIG_SETMASK, held)
        if isinstance(error, OSError):
            return False, f"{step} did not start ({release.plain(error.strerror or str(error))})."
        raise
    with process:
        try:
            signal.pthread_sigmask(signal.SIG_SETMASK, held)
            out, err = process.communicate(timeout=release.SECONDS)
        except subprocess.TimeoutExpired:
            _end(process)
            return False, f"{step} took longer than {release.SECONDS:g} s."
        except BaseException:
            _end(process)
            raise
    if process.returncode != 0:
        return False, release.refusal(f"{step} said", process.returncode, err)
    return True, out.decode(errors="replace")


def _end(process: _Started) -> None:
    """process, the tree under it and their groups killed, while process has not been reaped."""
    from claude_vm import proc

    if process.returncode is None:
        proc.end(process.pid)


def _raised(signum: int, frame: FrameType | None) -> None:
    raise Signalled(signum)


def _die_of(signum: int) -> None:
    """The process ended by signum at its default, as a run is: for SIGQUIT with no core."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(OSError, ValueError):
            stream.flush()
    if signum == signal.SIGQUIT:
        import resource

        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(resource.RLIMIT_CORE, (0, resource.getrlimit(resource.RLIMIT_CORE)[1]))
    signal.signal(signum, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signum})
    os.kill(os.getpid(), signum)
