"""aw install --newer in the installed program (cards H15 and H15a; docs/architecture/engine.md §16.3): a read answered
before any run, so with no lock, no job and no log, its children started here and waited for."""

from __future__ import annotations

import contextlib
import os
import signal
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from claude_vm.cli import install, release
from claude_vm.schema.words import EXITS

if TYPE_CHECKING:
    import subprocess


def answered(source: str, running: str, root: Path, cwd: Path, environ: Mapping[str, str]) -> int:
    """The newest release of source above running, its tags listed in root, and the interpreter as uv knows it, asked
    in cwd, each said in one line, nothing changed: done where both were read, refused where either was not, cancelled
    at a Ctrl-C."""
    try:
        step = f"The releases of {source}: git ls-remote"
        listed, tags = _read([*install.LS_REMOTE, "--", source], root, environ, step)
        if listed:
            print(install.release_line(install.tags_listed(tags), running, source))
        else:
            print(f"error: {tags}", file=sys.stderr)
        read, sentence = interpreter(environ, cwd)
        print(sentence, file=sys.stdout if read else sys.stderr)
    except KeyboardInterrupt:
        return EXITS["cancelled"]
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
    """argv's standard output, run in cwd with environ cleaned, in a process group of its own on /dev/null, within
    release.SECONDS, its group ended where it does not end in time or at a Ctrl-C; else the sentence that begins with
    step."""
    import subprocess

    pipe = subprocess.PIPE
    try:
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            env=release.cleaned(environ),
            stdin=subprocess.DEVNULL,
            stdout=pipe,
            stderr=pipe,
            process_group=0,
        )
    except OSError as error:
        return False, f"{step} did not start ({release.plain(error.strerror or str(error))})."
    with process:
        try:
            out, err = process.communicate(timeout=release.SECONDS)
        except subprocess.TimeoutExpired:
            _end(process)
            process.communicate()
            return False, f"{step} took longer than {release.SECONDS:g} s."
        except BaseException:
            _end(process)
            raise
    if process.returncode != 0:
        return False, release.refusal(f"{step} said", process.returncode, err)
    return True, out.decode(errors="replace")


def _end(process: subprocess.Popen[bytes]) -> None:
    """process's group killed, while process has not been reaped: the group is its own."""
    if process.returncode is None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
