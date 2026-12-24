"""The Proxmox hosts' SSH host keys a controller keeps (card L46d, docs/architecture/engine/11-control.md §16.11): in
the fleet's folder, one line a key, `<host> <type> <base64>`, each host by the fleet's name for it, never an address.
The controller's import writes it (keep, control/handover.py's _hops_kept): a host with none is refused its hopped
reach; the service hands a job's place its host's lines (read), never the file's path."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.fleet import paths

if TYPE_CHECKING:
    from claude_vm.ssh.hostkeys import Key

FILE: Final = "hop_keys"
MOST: Final = 1 << 20
_WRITING: Final = threading.Lock()


def path(where: paths.Home) -> Path:
    return paths.fleet_dir(where) / FILE


def read(where: paths.Home, host: str) -> tuple[str, ...]:
    """host's keys, each `<type> <base64>`, from the lines whose first field is host, exactly (review 647's L2: never
    a pattern's, a list's or a marker's): none where the file is not there, cannot be read, or files none for it."""
    from claude_vm.ssh import hostkeys

    try:
        with path(where).open("rb") as file:
            data = file.read(MOST)
    except OSError:
        return ()
    own = b"".join(line + b"\n" for line in data.splitlines() if line.split(b" ", 1)[0] == host.encode())
    return tuple(key.text for key in hostkeys.keys_in(own, host))


def keep(where: paths.Home, host: str, keys: Sequence[Key]) -> None:
    """host's keys put in place of those kept for it, every other host's kept, the file written whole at 0600;
    ValueError for a name that is not a host's or a key that is not a Key."""
    from claude_vm import store as atomic
    from claude_vm.fleet import files
    from claude_vm.schema import patterns
    from claude_vm.ssh import hostkeys

    if not isinstance(host, str) or not patterns.full("current_host", host):
        raise ValueError("a hop's keys are kept under its host's name alone")
    if not all(isinstance(key, hostkeys.Key) for key in keys):
        raise ValueError("a hop's key is kept as a Key, made by hostkeys.parse")
    with _WRITING:
        try:
            text = path(where).read_text(encoding="utf-8")
        except FileNotFoundError:
            text = ""
        files.folder(path(where).parent)
        atomic.replace(path(where), _rewritten(text, host, keys), 0o600, encoding="utf-8")


def _rewritten(text: str, host: str, keys: Sequence[Key]) -> str:
    """text, the file as it was, with host's lines those of keys alone, and every line not one host's dropped."""
    from claude_vm.schema import patterns

    named = ((line.split(" ", 1)[0], line) for line in text.splitlines())
    others = [line for first, line in named if first != host and patterns.full("current_host", first)]
    return "".join(f"{line}\n" for line in [*others, *(f"{host} {key.text}" for key in keys)])
