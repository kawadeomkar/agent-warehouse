"""What the helper's modules share, imported as ansible.module_utils.agent_warehouse: a session's ID, aw code's
manifest, a transcript's lines, the folders in a folder, a version's order, the user's own processes, and which of them
is claude (§7.6). Standard library only, and no AnsibleModule. playbooks/files/claude-start.sh keeps a copy of alive,
is_claude, process_argv and running_claude, and export.py of six utilities, each held equal by a test.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Iterator
from typing import Any

# §7.6
SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
MANIFEST_FORMAT = 1


def manifest_key(folder: str, session: str) -> str:
    """The manifest's name for the copy of ``session`` in ``folder``: its transcript's path under projects/."""
    return f"{folder}/{session}.jsonl"


def read_manifest(path: str, part: str = "sessions") -> dict[str, str]:
    """The copies just code recorded in ``path``, or {}: by default ``<folder>/<id>.jsonl`` to the digest it wrote.

    ``part`` names another record of the same file: ``subagents``, ``<folder>/<id>/subagents/<name>`` to the
    digest of each subagent file written with its session. A reader that knows only ``sessions`` ignores it.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    copies = found.get(part) if isinstance(found, dict) and found.get("format") == MANIFEST_FORMAT else None
    return {str(key): str(value) for key, value in copies.items()} if isinstance(copies, dict) else {}


def github_repo_paths(path: str) -> dict[str, list[str]]:
    """githubRepoPaths from the .claude.json Claude Code keeps in ``path``, or beside it in the home directory:
    owner/repo to the local paths Claude Code has seen it in, and nothing else of that file. {} where neither holds
    the key."""
    for candidate in (
        os.path.join(path, ".claude.json"),
        os.path.join(os.path.dirname(path.rstrip("/")), ".claude.json"),
    ):
        try:
            with open(candidate, encoding="utf-8") as handle:
                listed = json.load(handle).get("githubRepoPaths")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(listed, dict):
            return {
                str(repo): [str(item) for item in paths if isinstance(item, str)]
                for repo, paths in listed.items()
                if isinstance(paths, list)
            }
    return {}


def file_digest(path: str) -> str:
    """The SHA-256 of the file at ``path``, as the manifest records a copy's."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def transcript_entry(line: str | bytes) -> dict[str, Any]:
    """One line of a transcript as the object it holds, or {} for a line that is not a JSON object."""
    try:
        entry = json.loads(line)
    except ValueError:
        return {}
    return entry if isinstance(entry, dict) else {}


def folders(path: str) -> list[os.DirEntry[str]]:
    """The folders directly in ``path``, sorted by name, never one reached through a link; [] when it cannot be read."""
    try:
        return sorted(
            (entry for entry in os.scandir(path) if entry.is_dir(follow_symlinks=False)), key=lambda entry: entry.name
        )
    except OSError:
        return []


def version_key(text: str) -> tuple[int, ...]:
    """The numbers in ``text``, in order: 2.1.310 sorts after 2.1.39, and the kernel 6.8.0-87 after 6.8.0-9."""
    return tuple(int(part) for part in re.findall(r"\d+", text))


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OverflowError:
        return False
    return True


# §7.6
def is_claude(argv: list[str]) -> bool:
    """Whether a process's argv is Claude Code's: the native binary, or the npm package under node."""
    names = [os.path.basename(arg) for arg in argv[:2]]
    return "claude" in names or any("@anthropic-ai/claude-code" in arg for arg in argv[:2])


def process_argv(pid: int, proc: str = "/proc") -> list[str] | None:
    """The argv of process ``pid``, from /proc where there is one, else ps; None when it cannot be read, a ps that
    fails having read nothing included."""
    if os.path.isdir(os.path.join(proc, "self")):
        try:
            with open(os.path.join(proc, str(pid), "cmdline"), "rb") as handle:
                return [part.decode("utf-8", "replace") for part in handle.read().split(b"\0") if part]
        except FileNotFoundError:
            return []
        except OSError:
            return None
    try:
        found = subprocess.run(
            ["ps", "-o", "command=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if found.returncode != 0 and not found.stdout.strip():
        return None
    return found.stdout.split()


def running_claude(pid: int, proc: str = "/proc") -> bool:
    """Whether ``pid`` is a running claude. A pid reused by another program since is not; one unreadable is."""
    if not alive(pid):
        return False
    argv = process_argv(pid, proc)
    return argv is None or is_claude(argv)


def own_processes(proc: str = "/proc") -> Iterator[tuple[int, list[str], str]]:
    """(pid, argv, its folder in ``proc``) of each process of this user's that has an argv; none without ``proc``.

    /proc alone, never ps: a process that cannot be read, or that ends as it is read, is passed over.
    """
    try:
        names = os.listdir(proc)
    except OSError:
        return
    uid = os.getuid()
    for name in names:
        if not name.isdigit():
            continue
        base = os.path.join(proc, name)
        try:
            if os.stat(base).st_uid != uid:
                continue
            with open(os.path.join(base, "cmdline"), "rb") as handle:
                argv = [part.decode("utf-8", "replace") for part in handle.read().split(b"\0") if part]
        except OSError:
            continue
        if argv:
            yield int(name), argv, base
