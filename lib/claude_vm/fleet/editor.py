"""The person's editor on one file, in the foreground at their terminal: VISUAL's command, else EDITOR's, else vi,
waited for, and the file read back once it ends (docs/architecture/engine/9-fleet.md §16.9). While it runs a Ctrl-C or
a Ctrl-\\ is the editor's alone, and a SIGTERM or a SIGHUP is passed on to it and raised as Stopped once it has ended,
or at once around a question of the program's own (Held.at_once).
Every refusal is a Refused, one sentence, with nothing written. Standard library only."""

from __future__ import annotations

import contextlib
import os
import re
import signal
import threading
from collections.abc import Generator, Mapping, Sequence
from pathlib import Path
from typing import Any

NO_EDITOR = "error: the editor cannot be run ({why}): set VISUAL or EDITOR to one; nothing was written"
EDITOR_FAILED = "error: the editor ended with exit {code}: nothing was written"
KILLED = "error: the editor was ended by signal {number}: nothing was written"
NOT_TEXT = "error: what the editor left is not UTF-8 text: nothing was written"
NO_DOCUMENT = "error: the editor left no document to read ({why}): nothing was written"
NOT_A_COMMAND = "error: {variable} cannot be read as a command ({why}): nothing was opened"
STOPPED = "The command was stopped while its document was open: nothing was written."
LEFT_TO_IT = (signal.SIGINT, signal.SIGQUIT)
PASSED_ON = (signal.SIGTERM, signal.SIGHUP)
AT_DEFAULT = (*LEFT_TO_IT, signal.SIGPIPE, signal.SIGXFSZ)
VIMS = re.compile(r"(?:[gmr]?vim(?:x|diff)?|[gmr]?view|vim\.[A-Za-z0-9_]+|nvim(?:-qt)?)\Z")
FOREGROUND = re.compile(r"[gm](?:vim|view)\Z")
KEEPS_NOTHING = ("-i", "NONE", "-n", "-c", "setlocal noundofile nobackup")


class Refused(Exception):
    """The editor could not be run, failed, or left no text: its sentence."""


class Stopped(KeyboardInterrupt):
    """The command was ended by a signal, `number`, while its document was open: raised once the editor has ended, or
    at once at a question (Held.at_once)."""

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


def _vim(program: str) -> str | None:
    """The name of vim's or neovim's that program is, by the name given or by the file it resolves to; None for any
    other."""
    import shutil

    resolved = os.path.realpath(shutil.which(program) or program)
    for name in (os.path.basename(program), os.path.basename(resolved)):
        if VIMS.match(name):
            return name
    return None


def private(words: Sequence[str]) -> list[str]:
    """words with KEEPS_NOTHING where the program is vim or neovim (_vim): for a document of secrets. nvim-qt passes
    them on to nvim and keeps the foreground, gvim and mvim keep it; any other program, a vi that is no vim among
    them, is run as given."""
    if not words or (name := _vim(words[0])) is None:
        return list(words)
    program, rest = words[0], list(words[1:])
    if name == "nvim-qt":
        return [program, *rest, "--nofork", "--", *KEEPS_NOTHING]
    return [program, *(["-f"] if FOREGROUND.match(name) else []), *KEEPS_NOTHING, *rest]


class Held:
    """The stops noted while held is entered, by their signal's number, and the editor running then, if any."""

    def __init__(self) -> None:
        self.stops: list[int] = []
        self.child: int | None = None
        self.raising = False

    def note(self, number: int, _frame: object) -> None:
        self.stops.append(number)
        if self.child is not None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(self.child, number)
        if self.raising:
            raise Stopped(number)

    @contextlib.contextmanager
    def at_once(self) -> Generator[None]:
        """Stopped raised in the block for a stop noted already, or as one comes: around a question to the person."""
        self.raising = True
        try:
            if self.stops:
                raise Stopped(self.stops[0])
            yield
        finally:
            self.raising = False


@contextlib.contextmanager
def held() -> Generator[Held]:
    """PASSED_ON noted for the block and sent on to the editor edited runs in it, the handlers found put back at its
    end; Stopped raised there where one came. In the main thread alone."""
    hold = Held()
    if threading.current_thread() is not threading.main_thread():
        yield hold
        return
    previous: dict[int, Any] = {}
    try:
        for each in PASSED_ON:
            previous[each] = signal.signal(each, hold.note)
        yield hold
    finally:
        for each, handler in previous.items():
            signal.signal(each, signal.SIG_DFL if handler is None else handler)
    if hold.stops:
        raise Stopped(hold.stops[0])


def _quitting(_number: int, _frame: object) -> None:
    raise KeyboardInterrupt


@contextlib.contextmanager
def quit_as_ctrl_c() -> Generator[None]:
    """SIGQUIT, a Ctrl-\\, raised as a KeyboardInterrupt for the block, as a Ctrl-C is, the handler found put back at
    its end; in the main thread alone."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(signal.SIGQUIT, _quitting)
    try:
        yield
    finally:
        signal.signal(signal.SIGQUIT, signal.SIG_DFL if previous is None else previous)


@contextlib.contextmanager
def _left_to_it() -> Generator[None]:
    """LEFT_TO_IT ignored for the block, the handlers found put back at its end; in the main thread."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous: dict[int, Any] = {}
    try:
        for each in LEFT_TO_IT:
            previous[each] = signal.signal(each, signal.SIG_IGN)
        yield
    finally:
        for each, handler in previous.items():
            signal.signal(each, signal.SIG_DFL if handler is None else handler)


def edited(path: Path, words: Sequence[str], hold: Held | None = None) -> str:
    """The text the editor, words with path after them, left in path once it ended with exit 0, under hold, or a
    held of its own. Refused where it cannot be run, ends otherwise, or leaves no UTF-8 text; Stopped where a signal
    ended the command meanwhile."""
    if hold is not None:
        return _edited(path, words, hold)
    text = ""
    with held() as own:
        text = _edited(path, words, own)
    return text


def _inherited() -> list[tuple[int, int]]:
    """A close for each descriptor but the standard streams that a child would inherit."""
    closes = []
    for name in os.listdir("/dev/fd"):
        with contextlib.suppress(OSError):
            if int(name) > 2 and os.get_inheritable(int(name)):
                closes.append((os.POSIX_SPAWN_CLOSE, int(name)))
    return closes


def _edited(path: Path, words: Sequence[str], hold: Held) -> str:
    reaped = False
    with _left_to_it():
        try:
            child = os.posix_spawnp(
                words[0], [*words, str(path)], os.environ, file_actions=_inherited(), setsigdef=AT_DEFAULT
            )
        except OSError as error:
            raise Refused(NO_EDITOR.format(why=error.strerror or error)) from None
        hold.child = child
        try:
            if hold.stops:
                os.kill(child, hold.stops[0])
            ended = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
            reaped = True
        finally:
            hold.child = None
            if not reaped:
                os.kill(child, signal.SIGKILL)
                os.waitpid(child, 0)
    if hold.stops:
        raise Stopped(hold.stops[0])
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
