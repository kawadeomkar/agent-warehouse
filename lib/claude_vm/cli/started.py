"""Where aw was started, as one word of WORDS, as tools/check started tells it, and the folder a run takes from there as
a repository sync's source (docs/architecture/engine.md §16.3). Folders are compared by identity, never by name; git
says each folder's repository. The standard library, the printer, and runs/children.py's start_read, imported to ask
git."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from claude_vm.schema import printer

WORDS = ("this", "none", "elsewhere", "inside")
SOURCES = {"code": ("project", "session"), "deploy": ("project",)}
GIT_WITHIN = 10.0
UNREAD = "error: aw was started in {folder}, which cannot be read"


class Unread(Exception):
    """A start that cannot be read: its folder is gone, or cannot be entered."""


def said(unread: Unread) -> str:
    """unread's sentence, its folder as a shell reads it back, or as Python writes it where a terminal would not show
    it as it is."""
    name = str(unread)
    return UNREAD.format(folder=printer.quoted(name) if printer.shown(name) else ascii(name))


def here(environ: Mapping[str, str]) -> str:
    """The process's working folder, by its physical path; Unread, naming the folder PWD says, where it is gone."""
    try:
        return os.getcwd()
    except OSError:
        raise Unread(environ.get("PWD") or "a folder that is gone") from None


def _top(folder: str, environ: Mapping[str, str]) -> str:
    """The top of the work tree git finds folder in, with no GIT_ variable of environ's, "" where it finds none or does
    not answer within GIT_WITHIN; its tree ended where it does not end."""
    import subprocess

    from claude_vm import proc
    from claude_vm.runs import children

    argv = ["git", "-C", folder, "rev-parse", "--show-toplevel"]
    env = {name: value for name, value in environ.items() if not name.startswith("GIT_")}
    try:
        process = children.start_read(argv, env, "/")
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
) -> str | None:
    """The folder a run of verb with values carries from, start by its real path: only code's and deploy's, given an
    option of SOURCES, and only from another repository than checkout's, outside its folder (word). None otherwise."""
    if not any(values.get(option) for option in SOURCES.get(verb, ())):
        return None
    return os.path.realpath(start) if word(start, checkout, environ) == "elsewhere" else None
