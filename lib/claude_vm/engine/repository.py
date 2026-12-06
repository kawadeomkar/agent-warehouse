"""`code`'s repository sync, its read (card G53; §16.4): what a sync would carry from the folder `aw` was started in
(cli/started.py's source) to the VM's checkout of the same repository, said in today's words. The decisions are
repo_sync.py's; the reads are today's git_sync_info, run by the helper here and on the VM through the handoff's
helper_here and helper_there. Nothing is written at either end, and nothing it meets fails the run.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping
from typing import Any

from .. import repo_sync, sessions
from ..schema import printer
from ..text import and_list, plain_text, plural
from . import handoff, report

SIZE = "256M"
SUBDIR = "repo-sync"
MATTER = "repository"
VERB = "git_sync_info"
ELSEWHERE = "elsewhere"
DIRECTORY = re.compile(r"/[A-Za-z0-9._/-]+")


def on(settings: Mapping[str, object], asked: Any) -> bool:
    """Whether code reads a sync: repo_sync on, a source, and a project to match it to (--project, or --session's)."""
    return settings.get("repo_sync") is not False and bool(asked.source) and bool(asked.project or asked.session)


def refused(settings: Mapping[str, object], asked: Any) -> str:
    """The sentence that refuses a repo_sync_max_size that is no size where a sync is read, "" otherwise."""
    size = settings.get("repo_sync_max_size", SIZE)
    if not on(settings, asked) or str("" if size is None else size).strip().lower() in handoff.NO_BOUND:
        return ""
    if sessions.claude_sessions_cap(size) > 0:
        return ""
    return (
        "repo_sync_max_size is the most one repository sync sends, a size such as 256M or 1G, or 0 for no bound, not"
        f" {plain_text(str(size))}."
    )


def started(asked: Any) -> str:
    """The word cli/started.py gives asked's source (Source's word), which main's vm_repo_elsewhere is read from:
    "this" for this checkout, ELSEWHERE for another; "" without a source."""
    return str(asked.source[1]) if asked.source else ""


def folder_of(asked: Any) -> str:
    """The folder asked's source names, by its real path (Source's folder); "" without a source."""
    return str(asked.source[0]) if asked.source else ""


def elsewhere(asked: Any) -> bool:
    """Whether aw was started in another folder than this checkout: only then is a mismatch said."""
    return started(asked) == ELSEWHERE


def directory_said(files_dir: str, root: str, project: str) -> str:
    """code.yml's code_repo_dir_said: the one line where code's own directory is none a sync could be kept in."""
    if DIRECTORY.fullmatch(files_dir) and files_dir not in ("/", root) and "/../" not in f"{files_dir}/":
        return ""
    return (
        f"editor_files_dir, {plain_text(files_dir)}, is no directory code can keep the repository sync in, one plain"
        f" absolute path of letters, digits, . _ - and /, so nothing was carried to {project} there (repo_sync)."
    )


def said(plan: Mapping[str, Any], vm: str, project: str) -> str:
    """What a read says of plan (repo_sync_plan's) before anything is sent, in main's words of e50abdd1: what project
    on vm would get, the files' bytes, why its tree stays, what .worktreeinclude opted in and what stays here, and the
    switch; the plan's one line where it does not sync."""
    if not plan.get("sync"):
        return str(plan.get("why") or "")
    branches, tags, head = plan.get("branches") or {}, plan.get("tags") or {}, plan.get("head") or {}
    on_head = f"on {head['branch']}" if head.get("branch") else "on a detached HEAD"
    parts = [
        f"{plural(len(branches), 'branch', 'branches')} and {plural(len(tags), 'tag')}, {on_head} at "
        f"{str(head.get('commit') or '')[:8]}"
    ]
    if not plan.get("send") and plan.get("refs"):
        parts[0] = "no branch"
    ignored = plan.get("ignored") or []
    if ignored:
        parts.append(f"{plural(len(ignored), 'ignored file')} ({repo_sync._some(ignored)})")
    tree = plan.get("tree") or {}
    changed = sum(len(tree.get(key) or []) for key in ("modified", "deleted", "new", "links"))
    if tree.get("bring") and changed:
        parts.append(f"{plural(changed, 'change')} not committed")
    text = f"Read only, nothing sent: {project} on {vm} would get {plan['source']}'s {and_list(parts)}."
    if plan.get("file_bytes"):
        text += f" {repo_sync._size(plan['file_bytes'])} of files."
    if not tree.get("bring") and tree.get("why"):
        text += f" Its tree stays as it is there: {plain_text(str(tree['why']))}."
    included = plan.get("included") or []
    if included:
        named = repo_sync._some(included)
        text += f" Carried because .worktreeinclude names them, credentials by their names: {named}."
    left = [f"{item['what']} ({item['why']})" for item in plan.get("left") or []]
    if plan.get("stashes"):
        left.append(plural(plan["stashes"], "stash", "stashes"))
    if left:
        text += f" Left here: {repo_sync._some(left, 'more things')}."
    return text + " repo_sync: false turns this off."


def next_line(plan: Mapping[str, Any], opening: Any, project: str, applied: Mapping[str, Any] | None) -> str:
    """NEXT STEPS' repository line for plan: repo_sync_next's, given what the apply answered (none before the write,
    so ""), ending in code's line for project, with --editor where it is not the setting's and the host's flag."""
    values: dict[str, object] = {"name": str(opening.asked.name), "project": project}
    if opening.key != str(opening.settings.get("editor") or ""):
        values["editor"] = opening.key
    again = printer.line("code", values, refused=False, host_flag=opening.host.host_flag)
    return repo_sync.repo_sync_next(plan, str(opening.asked.name), project, applied, again=again)


def _names(there: Mapping[str, Any], key: str, folder: str, vm: str) -> list[str]:
    """there's key, a list of strings, or none where it is missing; anything else Stopped, in a sentence."""
    found = there.get(key)
    if found is None:
        return []
    if isinstance(found, list) and all(isinstance(each, str) for each in found):
        return found
    raise handoff.Stopped(f"The read of {folder} on {vm} answered its {key} as no list of names", refused=False)


def _repo(document: Mapping[str, Any]) -> dict[str, Any]:
    found = document.get("repo")
    return dict(found) if isinstance(found, Mapping) else {}


class Sync:
    """One run's repository sync, for opening (engine/code.py's Opening): read after the alias and said there."""

    def __init__(self, opening: Any) -> None:
        self.opening = opening
        self.on = on(opening.settings, opening.asked)
        self.plan: dict[str, Any] = {}
        self.text = ""

    async def read(self, settled: Mapping[str, Any]) -> None:
        """The match, the selection and the estimate, each where the one before allows, then what they found said
        under MATTER with NEXT STEPS' line; a read that fails said there too, never the run's end."""
        if not self.on:
            return
        opening = self.opening
        folder = str(settled["target"])
        project = posixpath.basename(folder)
        source = folder_of(opening.asked)
        try:
            self.text = await self._read(settled, folder, project, source)
        except handoff.Stopped as stopped:
            self.text = (
                f"{stopped.sentence.rstrip('.')}, so nothing of {source} was carried to {project} there (repo_sync)."
            )
        if self.text:
            report.say(opening.ctx, opening.machine, MATTER, self.text, next_line(self.plan, opening, project, None))

    async def _read(self, settled: Mapping[str, Any], folder: str, project: str, source: str) -> str:
        opening = self.opening
        values, vm, helper = opening.settings, str(opening.asked.name), opening.handoff
        here = _repo(await helper.helper_here(VERB, {"path": source}))
        there: dict[str, Any] = {}
        if here.get("git"):
            manifest = f"{settled['files_dir']}/{SUBDIR}/{project}/manifest.json"
            there = _repo(await helper.helper_there(VERB, {"path": folder, "manifest": manifest}, handoff.READING))
            there.update({key: _names(there, key, folder, vm) for key in ("carried", "tips")})
        match = repo_sync.repo_sync_match(here, there, project, vm, folder, elsewhere(opening.asked))
        if not match["sync"]:
            return str(match["said"])
        unkept = directory_said(str(settled["files_dir"]), str(settled["root"]), project)
        if unkept:
            return unkept
        asked = {
            "path": match["source"],
            "select": True,
            "ignored": values.get("repo_sync_ignored") is not False,
            "exclude": [str(each) for each in values.get("repo_sync_exclude") or ()],
            "previous": list(there.get("carried") or []),
        }
        selected = _repo(await helper.helper_here(VERB, asked))
        refs = repo_sync.repo_sync_sources(selected)
        size: dict[str, Any] = {}
        if refs:
            estimate = {"refs": refs, "known": list(there.get("tips") or [])}
            size = _repo(await helper.helper_here(VERB, {"path": match["source"], "estimate": estimate}))
        session = (helper.plan.get("session") or {}).get("branch", "") if opening.asked.session else ""
        cap = sessions.claude_sessions_cap(values.get("repo_sync_max_size", SIZE))
        self.plan = repo_sync.repo_sync_plan(selected, match, cap, int(size.get("bytes") or 0), str(session), there)
        return said(self.plan, vm, project)
