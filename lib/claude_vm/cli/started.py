"""Where aw was started, as one word of WORDS, as tools/check started tells it, and the folder a run takes from there as
a repository sync's source (docs/architecture/engine.md §16.3). Folders are compared by identity, never by name; git
says each folder's repository. The standard library, the printer and the patterns; runs/children.py's start_read,
imported to ask git, and runs/detached.py's SERVER, imported to tell the agents' server's runs."""

from __future__ import annotations

import errno
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from claude_vm.schema import patterns, printer

WORDS = ("this", "none", "elsewhere", "inside")
SOURCES = {"code": ("project", "session"), "deploy": ("project",)}
GIT_WITHIN = 10.0
CARRIED = ("this", "elsewhere")
UNREAD = "error: aw was started in {folder}, which cannot be read"
GONE = "error: aw was started in a folder that is gone, which cannot be read"
UNNAMED = "error: aw was started in a folder that cannot be read"
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class Unread(Exception):
    """A start that cannot be read: its folder cannot be entered, or is gone (Gone). Its folder, "" where none is
    known."""


class Gone(Unread):
    """A start whose folder is gone."""


class Source(NamedTuple):
    """A repository sync's source: the folder, by its real path, and its word, of CARRIED."""

    folder: str
    word: str


def said(unread: Unread) -> str:
    """unread's sentence, its folder as a shell reads it back, or as Python writes it where a terminal would not show
    it as it is; GONE where it is gone, UNNAMED where no folder is known."""
    name = str(unread)
    if isinstance(unread, Gone):
        return GONE
    if not name:
        return UNNAMED
    return UNREAD.format(folder=printer.quoted(name) if printer.shown(name) else ascii(name))


def here(environ: Mapping[str, str]) -> str:
    """The process's working folder, by its physical path; Gone where it is gone, Unread where it cannot be entered or
    getcwd is refused (macOS's, in a folder of mode 0), naming it where PWD names the same folder (_named)."""
    try:
        folder = os.getcwd()
    except OSError as error:
        if error.errno == errno.ENOENT:
            raise Gone("") from None
        raise Unread(_named(environ.get("PWD", ""))) from None
    if not os.access(folder, os.X_OK):
        raise Unread(folder)
    return folder


def _named(given: str) -> str:
    """given, where it is an absolute path to the working folder itself by stat, else "": never taken on its word."""
    try:
        same = os.path.isabs(given) and os.path.samestat(os.stat(given), os.stat("."))
    except OSError:
        return ""
    return given if same else ""


def _top(folder: str, environ: Mapping[str, str]) -> str:
    """The top of the work tree git finds folder in, with environ as tools/check started has it, "" where it finds none
    or does not answer within GIT_WITHIN; its tree ended where it does not end."""
    import subprocess

    from claude_vm import proc
    from claude_vm.runs import children

    argv = ["git", "-C", folder, "rev-parse", "--show-toplevel"]
    try:
        process = children.start_read(argv, environ, "/")
    except OSError:
        return ""
    with process:
        try:
            out, _ = process.communicate(timeout=GIT_WITHIN)
        except BaseException as error:
            if process.returncode is None:
                proc.end(process.pid)
            if isinstance(error, subprocess.TimeoutExpired):
                return ""
            raise
    lines = out.decode(errors="surrogateescape").splitlines()
    return lines[0] if process.returncode == 0 and len(lines) == 1 else ""


def _same(one: str, other: str | Path) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


def held(folder: str) -> bool:
    """Whether folder may be the session's folder the agents' server names (runs/detached.py's FOLDER): an absolute
    path to a folder, with no control character in it or in its real path."""
    if not os.path.isabs(folder) or CONTROL.search(folder) or not os.path.isdir(folder):
        return False
    return not CONTROL.search(os.path.realpath(folder))


def word(start: str, checkout: Path, environ: Mapping[str, str]) -> str:
    """start's word, a folder relative to checkout where it is not absolute: none for "" or a folder in no repository,
    this in checkout's repository, inside in another under checkout's folder, else elsewhere. Unread where start is
    not a folder that can be entered."""
    if not start:
        return "none"
    folder = os.path.join(checkout, start)
    if not os.path.isdir(folder) or not os.access(folder, os.X_OK):
        raise Unread(start)
    folder = os.path.realpath(folder)
    top = _top(folder, environ)
    if not top:
        return "none"
    mine = _top(str(checkout), environ)
    if mine and _same(top, mine):
        return "this"
    while True:
        if _same(folder, checkout):
            return "inside"
        parent = os.path.dirname(folder)
        if parent == folder:
            return "elsewhere"
        folder = parent


def source(
    verb: str, values: Mapping[str, object], start: str, checkout: Path, environ: Mapping[str, str]
) -> Source | None:
    """What a run of verb with values carries from: start by its real path and its word, only code's and deploy's,
    given an option of SOURCES, and only from checkout's repository or one outside its folder (CARRIED); for a run the
    agents' server started (runs/detached.py's SERVER names it), the session's folder it named in FOLDER, held again
    (held) in place of start, else nothing. None otherwise: a folder in no repository, another repository inside
    checkout's folder."""
    from claude_vm.runs.detached import FOLDER, SERVER

    if not any(values.get(option) for option in SOURCES.get(verb, ())):
        return None
    if patterns.full("job_id", environ.get(SERVER, "")):
        start = environ.get(FOLDER, "")
        if not held(start):
            return None
    found = word(start, checkout, environ)
    return Source(os.path.realpath(os.path.join(checkout, start)), found) if found in CARRIED else None
