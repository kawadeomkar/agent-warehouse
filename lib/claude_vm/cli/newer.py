"""aw install --newer in the installed program (cards H15 and H15a; §16.3): a read answered
before any run, so with no lock, no job and no log, its children started by runs/children.py's start_read and waited
for. A Ctrl-C ends the child that runs with its tree and exits 130; a SIGTERM, a SIGHUP or a SIGQUIT is taken as a
Ctrl-C is, then the process dies of it, as a run does (runs/attached.py); one that follows the first stops nothing of
the end it began."""

from __future__ import annotations

import os
import shutil
import signal
import sys
from collections.abc import Mapping
from pathlib import Path
from types import FrameType

from claude_vm.cli import install, release
from claude_vm.schema.words import EXITS

HELD = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
READS = (
    ("find", "--managed-python", "--system", install.MANAGED_PYTHON),
    ("list", install.MANAGED_PYTHON, "--output-format", "json"),
)
UNSET = ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_INTERNAL__PARENT_INTERPRETER")


class Signalled(BaseException):
    """The first of HELD come while --newer read."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def answered(source: str, running: str, root: Path, cwd: Path, environ: Mapping[str, str]) -> int:
    """The newest release of source above running, its tags listed in root, and the interpreter as uv knows it, asked
    in cwd, each said in one line, nothing changed: done where both were read, refused where either was not, cancelled
    at a Ctrl-C; at another of HELD the process dies of it. One ignored on the way in stays ignored, and one that comes
    after the first does nothing until the read's tree has ended, then what it does by default."""
    came: list[int] = []

    def once(signum: int, frame: FrameType | None) -> None:
        if not came:
            came.append(signum)
            raise Signalled(signum)

    found = {each: signal.getsignal(each) for each in HELD}
    taken = [each for each in HELD if found[each] in (signal.SIG_DFL, signal.default_int_handler)]
    try:
        for each in taken:
            signal.signal(each, once)
        status = _answered(source, running, root, cwd, environ)
        for each in taken:
            signal.signal(each, found[each])
        return status
    except Signalled as signalled:
        for each in taken:
            signal.signal(each, signal.SIG_DFL)
        if signalled.signum != signal.SIGINT:
            from claude_vm.runs import attached

            attached.die_of(signalled.signum)
        return 128 + signalled.signum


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
    """--newer's line of the interpreter, from READS (uv python find --managed-python --system 3.14 and uv python list
    3.14 --output-format json), run in cwd with no variable UNSET names and PATH the folder of the uv they run alone,
    which need no network; with whether uv answered so, its refusal where it did not."""
    # §16.3
    answers = []
    kept = {name: value for name, value in release.cleaned(environ).items() if name not in UNSET}
    uv = shutil.which("uv", path=kept["PATH"])
    if uv:
        kept["PATH"] = os.path.dirname(uv)
    for asked in READS:
        argv = ["uv", "python", *asked]
        read, answer = _read(argv, cwd, kept, " ".join(argv))
        if not read:
            return False, f"error: {answer}"
        answers.append(answer)
    try:
        return True, install.interpreter_line(answers[0].strip(), answers[1], cwd)
    except ValueError as error:
        return False, f"error: {error}."


def _read(argv: list[str], cwd: Path, environ: Mapping[str, str], step: str) -> tuple[bool, str]:
    """argv's standard output, run in cwd with environ cleaned (children.start_read), within release.SECONDS, its tree
    ended where it does not end in time or at the first of HELD, though that one comes as it is being ended; else the
    sentence that begins with step."""
    import subprocess

    from claude_vm import proc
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
        except BaseException as error:
            if process.returncode is None:
                try:
                    proc.end(process.pid)
                except BaseException:
                    proc.end(process.pid)
                    raise
            if isinstance(error, subprocess.TimeoutExpired):
                return False, f"{step} took longer than {release.SECONDS:g} s."
            raise
    if process.returncode != 0:
        return False, release.refusal(f"{step} said", process.returncode, err)
    return True, out.decode(errors="replace")
