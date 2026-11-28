"""The person's editor on one file, in the foreground at their terminal: VISUAL's command, else EDITOR's, else vi,
waited for, and the file read back once it ends (docs/architecture/engine/9-fleet.md §16.9). While it runs a Ctrl-C or
a Ctrl-\\ is the editor's alone, and a SIGTERM or a SIGHUP is passed on to it and raised as Stopped once it has ended.
Every refusal is a Refused, one sentence, with nothing written. Standard library only: subprocess when it runs."""

from __future__ import annotations

import contextlib
import os
import signal
import threading
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

NO_EDITOR = "error: the editor cannot be run ({why}): set VISUAL or EDITOR to one; nothing was written"
EDITOR_FAILED = "error: the editor ended with exit {code}: nothing was written"
KILLED = "error: the editor was ended by signal {number}: nothing was written"
NOT_TEXT = "error: what the editor left is not UTF-8 text: nothing was written"
NO_DOCUMENT = "error: the editor left no document to read ({why}): nothing was written"
NOT_A_COMMAND = "error: {variable} cannot be read as a command ({why}): nothing was opened"
STOPPED = "The command was stopped while the editor was open: nothing was written."
LEFT_TO_IT = (signal.SIGINT, signal.SIGQUIT)
PASSED_ON = (signal.SIGTERM, signal.SIGHUP)
VIMS = ("vi", "vim", "nvim", "view", "vim.basic", "vim.tiny")
KEEPS_NOTHING = ("-i", "NONE", "-n", "-c", "setlocal noundofile nobackup")


class Refused(Exception):
    """The editor could not be run, failed, or left no text: its sentence."""


class Stopped(KeyboardInterrupt):
    """The command was ended by a signal, `number`, while the editor ran: raised once the editor has ended."""

    def __init__(self, number: int) -> None:
        super().__init__(number)
        self.number = number


def command(environ: Mapping[str, str] | None = None) -> list[str]:
    """The editor's words: VISUAL's, else EDITOR's, split as a shell splits them, else vi. Refused where they cannot
    be split."""
    import shlex

    env = os.environ if environ is None else environ
    variable = "VISUAL" if env.get("VISUAL") else "EDITOR"
    try:
        return shlex.split(env.get(variable) or "") or ["vi"]
    except ValueError as error:
        raise Refused(NOT_A_COMMAND.format(variable=variable, why=error)) from None


def private(words: Sequence[str]) -> list[str]:
    """words, with KEEPS_NOTHING after the program where it is one of VIMS by its name: for a document of secrets."""
    if words and os.path.basename(words[0]) in VIMS:
        return [words[0], *KEEPS_NOTHING, *words[1:]]
    return list(words)


@contextlib.contextmanager
def _signals(child: Any, stops: list[int]) -> Iterator[None]:
    """LEFT_TO_IT ignored and PASSED_ON sent on to child, each noted in stops, for the block; in the main thread."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def forward(number: int, _frame: object) -> None:
        stops.append(number)
        with contextlib.suppress(ProcessLookupError):
            child.send_signal(number)

    previous: dict[int, Any] = {}
    try:
        for each in LEFT_TO_IT:
            previous[each] = signal.signal(each, signal.SIG_IGN)
        for each in PASSED_ON:
            previous[each] = signal.signal(each, forward)
        yield
    finally:
        for each, handler in previous.items():
            signal.signal(each, signal.SIG_DFL if handler is None else handler)


def edited(path: Path, words: Sequence[str]) -> str:
    """The text the editor, words with path after them, left in path once it ended with exit 0. Refused where it
    cannot be run, ends otherwise, or leaves no UTF-8 text; Stopped where a signal ended the command meanwhile."""
    import subprocess

    try:
        child = subprocess.Popen([*words, str(path)])
    except OSError as error:
        raise Refused(NO_EDITOR.format(why=error.strerror or error)) from None
    stops: list[int] = []
    try:
        with _signals(child, stops):
            ended = child.wait()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    if stops:
        raise Stopped(stops[0])
    if ended < 0:
        raise Refused(KILLED.format(number=-ended))
    if ended != 0:
        raise Refused(EDITOR_FAILED.format(code=ended))
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise Refused(NOT_TEXT) from None
    except OSError as error:
        raise Refused(NO_DOCUMENT.format(why=error.strerror or error)) from None
