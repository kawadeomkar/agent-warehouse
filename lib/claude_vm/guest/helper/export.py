"""The helper's verb `export`: what of a machine's Claude Code sessions a save reads, as the machine's account, from
`~/.claude`: each transcript's summary and whether just code's manifest records it, and each auto memory folder
(docs/architecture/engine/10-guest.md §16.10). Asked `manifest`, a path there or "", it prints one JSON document:
`sessions` and `memory`, or `error`, why nothing was read. Python 3.10 and the standard library alone.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
MANIFEST_FORMAT = 1
VERSION = re.compile(r"\d+(?:\.\d+)+")
CLAUDE = "~/.claude"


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


class Refused(Exception):
    """What the verb was asked is not what it takes: why."""


def summarize(path: str) -> dict[str, Any] | None:
    """What the transcript at path says about itself, its complete lines alone: cwd, version, branch and
    conversation; None where it cannot be read."""
    cwd = version = branch = ""
    best: tuple[int, ...] | None = None
    conversation = False
    try:
        with open(path, "rb") as handle:
            for line in handle:
                if not line.endswith(b"\n"):
                    break
                entry = transcript_entry(line)
                found_cwd, found_version, found_branch = entry.get("cwd"), entry.get("version"), entry.get("gitBranch")
                if not cwd and isinstance(found_cwd, str):
                    cwd = found_cwd
                if isinstance(found_version, str) and found_version != version and VERSION.fullmatch(found_version):
                    key = version_key(found_version)
                    if best is None or key > best:
                        version, best = found_version, key
                if isinstance(found_branch, str) and found_branch:
                    branch = found_branch
                if not conversation and entry.get("type") in ("user", "assistant"):
                    conversation = True
    except OSError:
        return None
    return {"cwd": cwd, "version": version, "branch": branch, "conversation": conversation}


def list_sessions(path: str, manifest: dict[str, str]) -> list[dict[str, Any]]:
    """Every transcript under path/projects, sorted by folder and ID, each with what a save reads of it: manifest, just
    code's record of its copies (read_manifest's), says whether it was copied there and is still as written."""
    copied_ids = {os.path.basename(key)[: -len(".jsonl")] for key in manifest}
    sessions: list[dict[str, Any]] = []
    for folder in folders(os.path.join(path, "projects")):
        try:
            files = sorted(os.scandir(folder.path), key=lambda entry: entry.name)
        except OSError:
            continue
        for item in files:
            session = item.name[: -len(".jsonl")] if item.name.endswith(".jsonl") else ""
            try:
                if not SESSION_ID.fullmatch(session) or not item.is_file(follow_symlinks=False):
                    continue
                stat = item.stat(follow_symlinks=False)
            except OSError:
                continue
            summary = summarize(item.path)
            if summary is None:
                continue
            try:
                recorded = manifest.get(manifest_key(folder.name, session))
                copied = recorded is not None and file_digest(item.path) == recorded
            except OSError:
                continue
            sessions.append(
                {
                    "id": session,
                    "folder": folder.name,
                    "mtime": stat.st_mtime,
                    "dir": os.path.isdir(os.path.join(folder.path, session)),
                    "recorded": session in copied_ids,
                    "copied": copied,
                    **summary,
                }
            )
    return sessions


def memory_folders(path: str) -> list[str]:
    """The folders under path/projects whose memory/ holds at least one file, at any depth."""
    found: list[str] = []
    for folder in folders(os.path.join(path, "projects")):
        memory = os.path.join(folder.path, "memory")
        if os.path.isdir(memory) and not os.path.islink(memory) and any(files for _, _, files in os.walk(memory)):
            found.append(folder.name)
    return found


def read(asked: dict[str, Any]) -> dict[str, Any]:
    """The verb's document for asked; Refused where asked is not what it takes."""
    if set(asked) != {"manifest"} or not isinstance(asked["manifest"], str) or "\0" in asked["manifest"]:
        raise Refused("export is asked manifest alone, a path on the machine or none")
    path = os.path.expanduser(CLAUDE)
    manifest = read_manifest(os.path.expanduser(asked["manifest"])) if asked["manifest"] else {}
    return {"sessions": list_sessions(path, manifest), "memory": memory_folders(path)}


def main(asked: dict[str, Any]) -> None:
    """The verb, run with asked: one JSON document on standard output."""
    try:
        document = read(asked)
    except Refused as refused:
        document = {"error": str(refused)}
    print(json.dumps(document), flush=True)
