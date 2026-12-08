"""The Claude Code sessions just code carries from this machine to a VM, and just destroy brings back: the filters of
filter_plugins/sessions.py.

playbooks/tasks/session_read.yml reads both ends with the modules in
playbooks/library/ and decides here, from what they read, which session goes
to which checkout on the VM. A session belongs to the repository its first
recorded directory is a checkout of, by that checkout's git origin: never by
a folder's name, which a renamed clone, a subfolder or another owner's
repository of the same name all get wrong (docs/architecture/lifecycle.md §4.9).
playbooks/tasks/session_save.yml decides here what of a VM's sessions exists
only there, before just destroy deletes it (§4.5).
Nothing here reads a file: the modules do, and only these values reach a filter. A refusal is a ValueError.
"""

from __future__ import annotations

import math
import re
import shlex
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

# Claude Code names a directory's folder under ~/.claude/projects/ by turning every character but an ASCII
# letter or digit into "-", and shortens a name longer than this with a hash of its own.
_FOLDER_LENGTH = 200
# A Claude Code worktree: <checkout>/.claude/worktrees/<name>, or a folder inside one.
_WORKTREE = re.compile(r"^(?P<checkout>/.+?)/\.claude/worktrees/[^/]+(?:/.*)?\Z")
_VERSION = re.compile(r"^(\d+(?:\.\d+)*)")
# What just destroy saves by: a folder as Claude Code names one, and a session's ID. Anything else
# a VM reports is left out, since the names travel to tar and become paths on this machine.
_SAVED_FOLDER = re.compile(r"[A-Za-z0-9-]+")
_SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# A size as the settings write one, vm_disk_size's way: a number and K, M, G or T, G when none is given.
_SIZE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:([KMGT])i?B?|(B))?", re.IGNORECASE)
# GitHub as a clone's origin names it: https, ssh, scp-like, and ssh over port 443.
_GITHUB = re.compile(
    r"^(?:(?:https|ssh)://(?:[^@/]+@)?(?:ssh\.)?github\.com(?::\d+)?/|(?:[^@/:]+@)?github\.com:)"
    r"(?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/?\Z",
    re.IGNORECASE,
)
# A value Ansible hands a filter, of what a module of playbooks/library/ read: JSON's, read where it is used (§7.6).
type Json = Any
type Record = Mapping[str, Json]
# A plan or a save as session_read.yml and session_save.yml read it: a value of its own kind under each key (§7.6).
type Plan = dict[str, Json]


def claude_project_folder(path: object) -> str:
    """Return the folder Claude Code files ``path``'s sessions and memory under.

    Every character but an ASCII letter or digit becomes "-": /home/dev/projects/my_app.v2 is
    -home-dev-projects-my-app-v2. A name over 200 characters is refused rather than guessed at,
    since Claude Code shortens it with a hash of its own.
    """
    folder = re.sub(r"[^A-Za-z0-9]", "-", str(path))
    if len(folder) > _FOLDER_LENGTH:
        raise ValueError(
            f"{path} is too long a path for a Claude Code project folder ({len(folder)} characters, at most"
            f" {_FOLDER_LENGTH}): Claude Code shortens such a name in a way just code does not repeat."
        )
    return folder


def git_repository(url: object) -> str:
    """Return the ``owner/repo`` a git remote URL names, lowercased, or "" for none.

    https, ssh and scp-like URLs alike (https://github.com/Owner/Repo.git, git@github.com:owner/repo,
    ssh://git@github.com/owner/repo/), and a local path by its last two folders. The host is not
    compared: a clone here may reach GitHub through an SSH alias of the user's own. GitHub's names
    are not case-sensitive, so neither is the comparison.
    """
    url = str(url or "").strip()
    if "://" in url:
        path = url.split("://", 1)[1].partition("/")[2]
    elif ":" in url and "/" not in url.split(":", 1)[0]:
        path = url.split(":", 1)[1]
    else:
        path = url
    parts = [part for part in path.split("/") if part]
    if len(parts) < 2:
        return ""
    owner, repo = parts[-2], parts[-1]
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    return f"{owner}/{repo}".lower() if repo else ""


def github_repository(url: object) -> str:
    """Return the ``owner/repo`` a GitHub origin names, lowercased, or "" for any other URL.

    The VM's checkouts are the ones just deploy cloned from GitHub, so on the VM nothing else names
    a repository: not a local path, which names only folders, nor another host's repository of the
    same owner and name, which is another repository.
    """
    found = _GITHUB.match(str(url or "").strip())
    if not found or found.group("owner") in (".", "..") or found.group("repo") in ("", ".", ".."):
        return ""
    return f"{found.group('owner')}/{found.group('repo')}".lower()


def projects_dir(given: object, home: object) -> str:
    """Where a VM's repositories live: ``given`` (vm_projects_dir), else projects in ``home``, the VM user's home.

    configure.yml's alias, just code, just status, destroy's save and the roles that clone into it and open Remote
    Control there all name it so, and the save must name exactly what just code names to find its manifest
    (just_code_dir): one definition, so none can say it another way. No trailing "/".
    """
    path = str(given or "") or f"{str(home).rstrip('/')}/projects"
    return path.rstrip("/") or "/"


def just_code_dir(projects: object, given: object = "") -> str:
    """just code's own directory on a VM: ``given`` (editor_files_dir), else .agent-warehouse in ``projects``.

    code.yml keeps the workspace files and the session copies' manifest there, and just destroy's
    save reads the manifest from it: one definition, so the two cannot disagree. No trailing "/".
    """
    path = str(given or "") or f"{str(projects).rstrip('/')}/.agent-warehouse"
    return path.rstrip("/") or "/"


def just_code_dir_1x(projects: object, given: object = "") -> str:
    """The same directory by its 1.x name, .claude-on-proxmox in ``projects``, or "" when ``given`` names one.

    code.yml moves it to just_code_dir's, once, and just destroy's save reads the manifest from it while it is the one
    there. A directory of the user's own (editor_files_dir) has no other name.
    """
    return "" if str(given or "") else f"{str(projects).rstrip('/')}/.claude-on-proxmox"


def _worktree_checkout(path: object) -> str:
    """The checkout a Claude Code worktree belongs to, or "" when ``path`` is in none."""
    found = _WORKTREE.match(str(path or ""))
    return found.group("checkout") if found else ""


def claude_session_dirs(sessions: Iterable[Record] | None) -> list[str]:
    """Return the directories to ask git about for ``sessions``: each first directory, and its worktree's checkout.

    The checkout is asked too because a worktree that is gone leaves its checkout, and the branch, behind.
    """
    dirs: list[str] = []
    for session in sessions or []:
        cwd = session.get("cwd") or ""
        for path in (cwd, _worktree_checkout(cwd)):
            if path and path not in dirs:
                dirs.append(path)
    return dirs


def _version(text: object) -> tuple[int, ...] | None:
    found = _VERSION.match(str(text or "").strip())
    return tuple(int(part) for part in found.group(1).split(".")) if found else None


def _under(path: str, top: str) -> bool:
    """Whether ``path`` is ``top`` or inside it, ignoring case: macOS paths are not case-sensitive."""
    path, top = path.rstrip("/").lower(), top.rstrip("/").lower()
    return bool(top) and (path == top or path.startswith(top + "/"))


def _repository(session: Record, here: Mapping[str, Record], repo_paths: Record | None) -> tuple[str, str, str]:
    """The repository a session belongs to, the directory that says so, and how: (repo, dir, how).

    Its first directory's origin; for a directory that is gone, the origin of the checkout its worktree
    belonged to, then the repository githubRepoPaths in ~/.claude.json lists it under. ``how`` says
    why there is none when ``repo`` is "".
    """
    cwd = session.get("cwd") or ""
    if not cwd:
        return "", "", "no directory is recorded in it"
    for path in (cwd, _worktree_checkout(cwd)):
        found = here.get(path) if path else None
        if found and found.get("exists"):
            repo = git_repository(found.get("origin"))
            if repo:
                return repo, path, "origin"
            return "", path, f"{path} is not a git checkout with an origin"
    listed = sorted(
        {
            str(repo).lower()
            for repo, paths in (repo_paths or {}).items()
            for listed_path in paths or []
            if _under(cwd, str(listed_path))
        }
    )
    if len(listed) == 1:
        return listed[0], "", "githubRepoPaths"
    return "", "", f"{cwd} is gone"


def _checkout(repo: str, by_repo: Mapping[str, list[Record]], project: object) -> tuple[Record | None, str]:
    """The VM's checkout of ``repo``, or None and why: the one, or of several the one named like the repository."""
    found = by_repo.get(repo, [])
    if project:
        found = [checkout for checkout in found if checkout["name"] == project]
    if len(found) == 1:
        return found[0], ""
    if not found:
        return None, "none"
    named = [checkout for checkout in found if checkout["name"].lower() == repo.split("/")[1]]
    if len(named) == 1:
        return named[0], ""
    return None, ", ".join(sorted(checkout["name"] for checkout in found))


def claude_sessions_plan(
    sessions: Iterable[Record] | None,
    here: Iterable[Record] | None,
    there: Iterable[Record] | None,
    version: object,
    repo_paths: Record | None = None,
    dest: object = "",
    wanted: object = "",
    project: object = "",
    vm: object = "the VM",
    open_there: Iterable[object] | None = None,
    cap: float = 0,
    subagents: object = True,
    mirrored: Record | None = None,
) -> Plan:
    """Decide which of this machine's sessions go to which checkout on the VM.

    ``sessions`` is claude_sessions_info's list for this machine, ``here`` git_checkouts_info's for
    the directories claude_session_dirs named, ``there`` its list of the VM's projects - each of a
    repository only by a GitHub origin (github_repository): here any origin names one, since a
    clone here may reach GitHub through an SSH alias of the user's own - ``version``
    the VM's Claude Code ("" without one), ``repo_paths`` githubRepoPaths from this machine's
    ~/.claude.json, ``dest`` the VM's Claude configuration directory. ``wanted`` is --session, which is
    planned whatever its age, and ``project`` --project, which with it must name the checkout.
    ``open_there`` holds the IDs a running claude on the VM has open (claude_sessions_info's
    ``registered`` there): such a copy is left, never replaced under the claude holding it.

    Returns ``sessions``, one item per session to copy, as claude_sessions_copy takes it: its ID, its
    folder here - kept on the VM, so that --continue in a checkout never picks a copy up - the
    checkout it continues in and the memory folder its recorded prompt is pointed at. ``files`` is
    what rsync sends for them, relative to the projects folder; ``repositories`` their repositories.
    ``newer``, ``ambiguous``, ``twice`` (an ID in more than one folder here, which ``claude --resume
    <id>`` could not choose between) and ``open`` are the sessions left out for a reason worth saying;
    one of no repository the VM has cloned is in none. ``session`` is --session's own entry, with
    ``problem`` the reason it cannot be opened, or "".

    ``cap`` (claude_sessions_sync_max_size in bytes, 0 for none) bounds what one copy sends: the newest
    sessions first, each kept while its transcript and tool results fit in what is left, --session's own
    always. ``bytes`` is what the sessions kept hold, ``over`` the IDs left out for the bound and
    ``over_bytes`` what they hold.

    ``subagents`` (claude_sessions_sync_subagents): each session's ``subagents/`` goes with it, in ``files`` and
    counted in its size; without it, neither.

    ``mirrored`` is claude_sessions_info's reading of the VM's mirror, what earlier runs sent: the bound counts what
    the mirror lacks of each session, which is what rsync sends, rather than its whole size. A transcript only
    grows, so one shorter here than there was written anew, and counts whole. ``bytes`` and ``over_bytes`` are
    then what is sent and what is left. ``mirror`` names, as ``<folder>/<id>``, every session whose copy in the
    mirror stays: each of a repository the VM has, sent this time or not.
    """
    checkouts = {item["path"]: item for item in here or [] if item.get("path")}
    by_repo: dict[str, list[Record]] = {}
    for checkout in there or []:
        repo = github_repository(checkout.get("origin"))
        if repo:
            by_repo.setdefault(repo, []).append(checkout)
    vm_version = _version(version)
    plan: Plan = {
        "sessions": [],
        "files": [],
        "newer": [],
        "ambiguous": [],
        "twice": [],
        "open": [],
        "over": [],
        "mirror": [],
        "session": {},
    }
    kept: list[tuple[Record, Record, str, bool]] = []
    folders_of: dict[object, set[object]] = {}
    for session in sessions or []:
        folders_of.setdefault(session.get("id"), set()).add(session.get("folder"))
    open_there = {str(sid) for sid in open_there or []}
    repositories: set[str] = set()
    plan["claude"] = vm_version is not None
    for session in sorted(sessions or [], key=lambda item: (item.get("id", ""), item.get("folder", ""))):
        repo, path, how = _repository(session, checkouts, repo_paths)
        own = session.get("id") == wanted
        checkout, why = _checkout(repo, by_repo, project if own else "") if repo else (None, "none")
        newer = (_version(session.get("version")) or ()) > (vm_version or ())
        if own:
            plan["session"] = {
                "id": wanted,
                "folder": session.get("folder", ""),
                "cwd": session.get("cwd") or "",
                "dir": path,
                "how": how,
                "repository": repo,
                "branch": session.get("branch") or "",
                "checkout": checkout["path"] if checkout else "",
                "name": checkout["name"] if checkout else "",
            }
        if not session.get("conversation"):
            continue
        # Its copy in the VM's mirror stays while its repository is there, whatever leaves it out this time - no
        # Claude Code there, a newer one here, a claude there holding it, the bound - so that the next run counts
        # only what the mirror lacks of it (_lacking), never the whole of it again.
        if checkout:
            plan["mirror"].append(f"{session.get('folder', '')}/{session['id']}")
        # Without Claude Code on the VM there is nothing to resume a copy with: none is made, and the run says why.
        if vm_version is None:
            continue
        # --session's own cases are refused with their reason instead (_session_problem, session_read.yml).
        if not own and len(folders_of[session["id"]]) > 1:
            if session["id"] not in plan["twice"]:
                plan["twice"].append(session["id"])
            continue
        if not own and session["id"] in open_there:
            plan["open"].append(session["id"])
            continue
        if checkout and not newer:
            kept.append((session, checkout, repo, own))
        elif checkout:
            plan["newer"].append(session["id"])
        elif why != "none":
            plan["ambiguous"].append({"id": session["id"], "repository": repo, "names": why})
    plan["over"], plan["bytes"], plan["over_bytes"] = _within(kept, cap, subagents, mirrored)
    for session, checkout, repo, _ in kept:
        if session["id"] in plan["over"]:
            continue
        plan["sessions"].append(
            {
                "id": session["id"],
                "folder": session["folder"],
                "checkout": checkout["path"],
                "memory": f"{dest}/projects/{claude_project_folder(checkout['path'])}/memory/",
            }
        )
        plan["files"].append(f"{session['folder']}/{session['id']}.jsonl")
        if session.get("tools"):
            plan["files"].append(f"{session['folder']}/{session['id']}/tool-results")
        if subagents and session.get("subagents"):
            plan["files"].append(f"{session['folder']}/{session['id']}/subagents")
        repositories.add(repo)
    if wanted:
        plan["session"]["problem"] = _session_problem(plan["session"], sessions, wanted, by_repo, project, version, vm)
    plan["repositories"] = sorted(repositories)
    # The Claude Code a session left out as newer needs: the newest of theirs.
    newer = [session.get("version") for session in sessions or [] if session.get("id") in plan["newer"]]
    plan["newer_version"] = max(
        (str(found) for found in newer if _version(found)), key=lambda found: _version(found) or (), default=""
    )
    return plan


def _bytes(value: object) -> int:
    """``value`` as a count of bytes; 0 for anything that is none, as the VM's own reading may hold."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0
    return max(0, int(value))


def _lacking(session: Record, subagents: object, mirrored: Record | None) -> int:
    """The bytes of ``session`` the VM's mirror lacks: its transcript's and tool results' growth since an earlier run
    sent them, and its subagents' while they go with it; the whole of it where the mirror holds none, or holds a
    longer transcript, which this one was not written on to.

    The VM reports its mirror, and the VM runs an agent: what it holds of each part - the transcript, the tool
    results, the subagents - counts for at most what that part holds here, and a value that is no count for
    nothing. A mirror made to look larger than it is can only make a session already copied there count less.
    """
    transcript = _bytes(session.get("transcript"))
    tools = max(0, _bytes(session.get("size")) - transcript)
    agents = _bytes(session.get("subagents_size")) if subagents else 0
    there = (mirrored or {}).get(f"{session.get('folder')}/{session.get('id')}.jsonl")
    if not isinstance(there, dict):
        return transcript + tools + agents
    there_transcript = _bytes(there.get("transcript"))
    if transcript >= there_transcript:
        tools -= min(tools, max(0, _bytes(there.get("size")) - there_transcript))
        transcript -= there_transcript
    if subagents:
        agents -= min(agents, _bytes(there.get("subagents_size")))
    return transcript + tools + agents


def _within(
    kept: Iterable[tuple[Record, Record, str, bool]],
    cap: float,
    subagents: object = True,
    mirrored: Record | None = None,
) -> tuple[list[str], int, int]:
    """Which of ``kept`` (session, checkout, repository, whether it is --session's) one copy sends under ``cap``
    bytes, 0 for no bound: (the IDs left out, the bytes sent, the bytes left out). --session's own first, then the
    newest; one that does not fit in what is left is left out, and an older one that does is kept. What a session
    counts is what the VM's mirror lacks of it (_lacking)."""
    out: list[str] = []
    sent, over = 0, 0
    for session, _, _, own in sorted(kept, key=lambda item: (not item[3], -float(item[0].get("mtime") or 0))):
        size = _lacking(session, subagents, mirrored)
        if cap and not own and sent + size > cap:
            out.append(session["id"])
            over += size
            continue
        sent += size
    return out, sent, over


def _session_problem(
    entry: Record,
    sessions: Iterable[Record] | None,
    wanted: object,
    by_repo: Mapping[str, list[Record]],
    project: object,
    version: object,
    vm: object,
) -> str:
    """Why --session cannot be opened on the VM, or "". The git checks come after, in session_read.yml."""
    found = [session for session in sessions or [] if session.get("id") == wanted]
    if not found:
        return f"There is no session {wanted} on this machine: no {wanted}.jsonl in a folder of Claude Code's projects."
    if len(found) > 1:
        folders = ", ".join(sorted(session.get("folder", "") for session in found))
        return f"Session {wanted} is in more than one folder here ({folders}), so which one to continue is unclear."
    session, repo = found[0], entry.get("repository", "")
    names = ", ".join(sorted(checkout["name"] for checkout in by_repo.get(repo, [])))
    if not session.get("conversation"):
        return f"Session {wanted} has no messages to continue."
    if session.get("open"):
        return (
            f"Session {wanted} is open on this machine (claude, pid {session['open']}). Exit it here first: a session"
            " continues in one place at a time."
        )
    if not repo:
        return f"Session {wanted} belongs to no repository {vm} could have: {entry.get('how')}."
    if not entry.get("dir"):
        return (
            f"Session {wanted} ran in {entry.get('cwd')}, which is gone, so whether its work is committed and pushed"
            " cannot be checked."
        )
    if _version(version) is None:
        return f"Claude Code is not installed on {vm} yet: just deploy {vm} --only configure installs it."
    if not entry.get("checkout") and project and names:
        return f"--project {project} on {vm} is not a checkout of {repo}; {names} is."
    if not entry.get("checkout") and names:
        return f"{vm} has more than one checkout of {repo} ({names}): name the one to open with --project <folder>."
    if not entry.get("checkout"):
        return (
            f"{vm} has no checkout of {repo}. just deploy {vm} --only configure clones your own repositories; one of"
            " another owner's, or a fork, is not cloned."
        )
    if (_version(session.get("version")) or ()) > (_version(version) or ()):
        return (
            f"Session {wanted} was last written by Claude Code {session.get('version')}, newer than {vm}'s {version}."
            " Update it there (claude update), then run this again."
        )
    if entry.get("branch") in ("", "HEAD"):
        return f"Session {wanted} last ran on no branch (a detached HEAD), so there is no branch to bring {vm} to."
    return ""


def _written(mtime: Json) -> str:
    try:
        return datetime.fromtimestamp(float(mtime or 0), UTC).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return ""


def claude_sessions_saved(sessions: Iterable[Record] | None, memory: Iterable[object] | None, dest: object) -> Plan:
    """What of a VM's Claude Code sessions just destroy saves into ``dest``, and the list kept beside them.

    ``sessions`` and ``memory`` are claude_sessions_info's for the VM, read with its manifest. Saved:
    every session that holds a message and is not a copy just code wrote that is still as written -
    this machine has that one - with the folder beside it, and every auto memory folder. What the VM
    reports is not trusted: a session or folder not named as Claude Code names them is left out and
    counted, never handed on. Returns ``files``, relative to the VM's projects folder, for
    claude_sessions_fetch; ``sessions``, one item per session saved for sessions.json, with the
    command that continues it here and the newest Claude Code that wrote it; ``newest``, the newest of
    those, which resuming them here needs at least; ``started`` and ``continued``, how many began on the
    VM and how many are copies continued there; ``memory``, the folders saved; ``refused``, how many
    were left out.
    """
    refused = 0
    kept: list[Record] = []
    for session in sorted(sessions or [], key=lambda item: (str(item.get("folder", "")), str(item.get("id", "")))):
        if not session.get("conversation") or session.get("copied"):
            continue
        if not _SAVED_FOLDER.fullmatch(str(session.get("folder", ""))) or not _SESSION_ID.fullmatch(
            str(session.get("id", ""))
        ):
            refused += 1
            continue
        kept.append(session)
    files: list[str] = []
    listed: list[dict[str, Json]] = []
    for session in kept:
        key = f"{session['folder']}/{session['id']}"
        files.append(f"{key}.jsonl")
        if session.get("dir"):
            files.append(key)
        transcript = f"{dest}/projects/{key}.jsonl"
        listed.append(
            {
                "id": session["id"],
                "folder": session["folder"],
                "cwd": str(session.get("cwd") or ""),
                "branch": str(session.get("branch") or ""),
                # Its digits alone: the VM reports it.
                "version": ".".join(map(str, _version(session.get("version")) or ())),
                "written": _written(session.get("mtime")),
                "started_on_the_vm": not session.get("recorded"),
                "transcript": transcript,
                "resume": f"claude --resume {shlex.quote(transcript)}",
            }
        )
    folders = sorted(str(folder) for folder in memory or [])
    refused += sum(1 for folder in folders if not _SAVED_FOLDER.fullmatch(folder))
    folders = [folder for folder in folders if _SAVED_FOLDER.fullmatch(folder)]
    files += [f"{folder}/memory" for folder in folders]
    started = sum(1 for item in listed if item["started_on_the_vm"])
    versions = [item["version"] for item in listed if item["version"]]
    return {
        "files": files,
        "sessions": listed,
        "newest": max(versions, key=lambda found: _version(found) or ()) if versions else "",
        "started": started,
        "continued": len(listed) - started,
        "memory": folders,
        "refused": refused,
    }


def claude_sessions_cap(size: object) -> int:
    """destroy_sessions_max_size in bytes: the most the files of one VM's save may hold (4G, 500M, 4096B; a number
    alone is gigabytes, as vm_disk_size's is). 0 for a value that is no size, or none - "", 0, false: destroy.yml
    refuses it before any VM starts, rather than take the default in its place."""
    match = _SIZE.fullmatch(str(size if size is not None else "").strip())
    if not match:
        return 0
    if match.group(3):
        return int(float(match.group(1)))
    return int(float(match.group(1)) * 1024 ** ("KMGT".index((match.group(2) or "G").upper()) + 1))


def claude_sessions_listed(rows: Iterable[Sequence[Json]] | None) -> str:
    """just code's words for the sessions it left out: each ``[before, ids, after]`` with IDs, the IDs between.

    An ID is said by its first eight characters, as /resume lists it; nothing of a transcript is.
    """
    return "".join(
        f"{before}{', '.join(str(sid).split('-')[0] for sid in ids)}{after}" for before, ids, after in rows or [] if ids
    )
