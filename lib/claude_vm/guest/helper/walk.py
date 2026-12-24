"""The walk from / to a folder of root's (card L20a, docs/architecture/engine/10-guest.md §16.10), shared by the
marker's verbs (marker.py) and the run lock's (runlock.py): each folder opened relative to the last with O_NOFOLLOW,
each, / too, the owner's with no group or other write bit, the last made where missing and asked. Python 3.10, the
standard library alone."""

from __future__ import annotations

import errno
import os
import stat
from collections.abc import Sequence

IN_THE_WAY, FAILED = 4, 5
OPENING = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FOLDER_MODE = 0o755
UNSAFE = "unsafe-path"
LINKED_FOLDER = "linked-folder"
WALK_KINDS = {errno.ELOOP: "link", errno.ENOTDIR: "not-a-directory"}


def named(error: OSError) -> str:
    """error's errno by its name (EIO where it has none)."""
    return errno.errorcode.get(error.errno or errno.EIO, "EIO")


def safe(descriptor: int, owner: tuple[int, int]) -> bool:
    """Whether the folder open at descriptor is owner's, and no group or other may write it."""
    seen = os.fstat(descriptor)
    return seen.st_uid == owner[0] and not seen.st_mode & 0o022


def _in_the_way(parent: int, name: str, error: OSError) -> tuple[int, dict[str, object]]:
    try:
        linked = stat.S_ISLNK(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode)
    except OSError:
        linked = False
    return IN_THE_WAY, {"error": LINKED_FOLDER if linked else WALK_KINDS[error.errno or errno.ENOTDIR]}


def walked(
    root: str, owner: tuple[int, int], folders: Sequence[str], make: bool
) -> int | tuple[int, dict[str, object]] | None:
    """The last of folders opened from root a folder at a time, each owner's that no group or other may write, the
    last made owner's at FOLDER_MODE where missing and make, one another made first taken as found: its descriptor;
    None where a folder is missing and not make; otherwise what to answer (IN_THE_WAY or FAILED and its line)."""
    try:
        here = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as error:
        return FAILED, {"error": named(error)}
    made = False
    for name in folders:
        try:
            if not safe(here, owner):
                return IN_THE_WAY, {"error": UNSAFE}
            if make and name == folders[-1]:
                try:
                    os.mkdir(name, FOLDER_MODE, dir_fd=here)
                    made = True
                except FileExistsError:
                    pass
            following = os.open(name, OPENING, dir_fd=here)
        except FileNotFoundError:
            return (FAILED, {"error": "ENOENT"}) if make else None
        except OSError as error:
            return _in_the_way(here, name, error) if error.errno in WALK_KINDS else (FAILED, {"error": named(error)})
        finally:
            os.close(here)
        here = following
    try:
        if made:
            os.fchown(here, *owner)
            os.fchmod(here, FOLDER_MODE)
        if not safe(here, owner):
            os.close(here)
            return IN_THE_WAY, {"error": UNSAFE}
    except OSError as error:
        os.close(here)
        return FAILED, {"error": named(error)}
    return here
