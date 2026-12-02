"""This computer's own ID, kept in the fleet's state folder beside its jobs and named on each line a run leaves on a
machine (docs/architecture/engine.md §16.8): `read(state)` it, "" where none is kept, and `own(state)` it, made at its
first use."""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

from claude_vm.fleet import paths

ID = re.compile(r"[0-9a-f]{16}")


def read(state: str | os.PathLike[str]) -> str:
    """The ID the state folder state keeps, "" where it keeps none or what it keeps is no ID."""
    try:
        text = (Path(state) / paths.COMPUTER).read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return ""
    found = text.removesuffix("\n")
    return found if ID.fullmatch(found) else ""


def own(state: str | os.PathLike[str]) -> str:
    """The ID state keeps, made and written there under its short lock where it keeps none. OSError where the
    folder cannot take it; ValueError where it holds a file of that name that is no ID, which a person removes."""
    from claude_vm.fleet import files
    from claude_vm.runs import locks

    where = Path(state) / paths.COMPUTER
    files.folder(state)
    with locks.short(state, where):
        found = read(state)
        if found:
            return found
        if where.exists():
            raise ValueError(f"{where} holds no computer's ID: remove it, and the next run makes one")
        made = secrets.token_hex(8)
        files.write(where, made + "\n")
        return made
