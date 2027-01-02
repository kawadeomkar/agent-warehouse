"""The VMs a controller's take job left with the fleet key alone (card L19c, docs/architecture/engine/12-handover.md
§16.12): their identities, one a line, in the fleet's folder, kept there by the service as each take ends so, dropped
as a destroy's job that deleted one closes (card L46r), and read by the controller's deploy (card L46d), never from job
rows or a computer's record."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Final

from claude_vm.fleet import paths

FILE: Final = "taken"
_WRITING: Final = threading.Lock()


def path(where: paths.Home) -> Path:
    return paths.fleet_dir(where) / FILE


def read(where: paths.Home) -> frozenset[str]:
    """The identities kept, each a VM's (checks.HOST_KEY_ALIAS_RE); none where the file is not there."""
    from claude_vm import checks

    try:
        text = path(where).read_text(encoding="utf-8")
    except FileNotFoundError:
        return frozenset()
    return frozenset(line for line in text.splitlines() if checks.HOST_KEY_ALIAS_RE.fullmatch(line))


def keep(where: paths.Home, identity: str) -> None:
    """identity, a VM's, kept beside those kept, the file written whole (files.write); ValueError for any other."""
    from claude_vm import checks
    from claude_vm.fleet import files

    if not checks.HOST_KEY_ALIAS_RE.fullmatch(identity):
        raise ValueError("a VM is kept as taken by its identity alone")
    with _WRITING:
        kept = read(where)
        if identity not in kept:
            files.write(path(where), "".join(f"{each}\n" for each in sorted(kept | {identity})))


def drop(where: paths.Home, identity: str) -> None:
    """identity kept no more, the file written whole where it was kept (files.write); nothing where it was not."""
    from claude_vm.fleet import files

    with _WRITING:
        kept = read(where)
        if identity in kept:
            files.write(path(where), "".join(f"{each}\n" for each in sorted(kept - {identity})))
