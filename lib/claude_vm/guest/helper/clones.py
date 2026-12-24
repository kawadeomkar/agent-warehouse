"""The helper's verb `clones`: the checkouts of one machine's projects folder, cloned where missing and pulled where
asked, run by the machine's own python3 as its account (docs/architecture/engine/10-guest.md §16.10).

A program for the machine, as main.py is: Python 3.10 and the standard library alone, never claude_vm. It is 2.x's
github_projects role's module git_clone_many (gone with card K28) in plain code, with what the role did around it
beside: GitHub's published SSH host keys put in the account's known_hosts, and the checkouts that were there before
pulled.

What it is asked, a JSON object: `dir`, the projects folder, absolute; `repos`, each repository as the engine selected
it (`name`, `full_name`, `clone_url`, `ssh_url`, `default_branch`); `url`, which of each one's URLs is cloned
(`clone_url` over https, `ssh_url` over ssh); `depth`, a shallow clone's depth, 0 the whole history; `jobs`, how many
clones run at once; `timeout`, the seconds one git command may take, 0 none; `pull`, whether the checkouts that exist
are pulled; `known_hosts`, the key lines (`<type> <base64>`) to trust for github.com, none over https; and `check`,
true to change nothing and say what would change.

- A clone is made into `<folder>.aw-partial` and renamed into place only once git has finished, so a folder named for a
  repository is always a whole checkout; a failed clone's partial folder is removed, and so is one an earlier run left
  behind. A folder that exists is left as it is, whatever it holds: nothing removes a checkout. Every repository is
  tried, and each that failed is named with git's last line.
- A name that is no folder name (a separator, a leading dot) is refused and nothing written for it.
- A pull, only where asked and only of a checkout that was there before this run, and only of the repository the folder
  is: no link, its own work tree's top (never one around it), its origin the repository's clone_url or ssh_url as its
  config holds it (its host and owner/name, in any case, `.git` and the scheme's spelling aside; never as an insteadOf
  rewrites it), its HEAD the default branch, and no local change to what git tracks; anything else is named and left.
  The default branch is fetched, with no depth, and moved on by a fast-forward alone, so that a commit of the
  person's own is never lost, and a branch that cannot fast-forward is named and left.
- known_hosts gains each key line for github.com it lacks, and loses a line of github.com's alone of a type the keys
  name with another key, which is replaced; the file is written whole and renamed into place, 0600, its folder 0700.

git runs with prompts off (GIT_TERMINAL_PROMPT=0), each command in a process group of its own, so that one past its
time is ended with every helper it started. It prints one JSON document: `folder` (whether the projects folder is
there), `known_hosts` (whether it changed, or would), `cloned`, `skipped_existing`, `leftovers`, `not_cloned` (each
with git's status and its last line), `pulled`, `not_pulled` (git's own failures) and `left` (the checkouts a pull
leaves as they are, each with why); or `error`, why nothing was done.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import urllib.parse
from collections.abc import Mapping
from typing import TypedDict

PARTIAL = ".aw-partial"
# A folder name git and the projects folder can both take: no separator, no leading dot.
FOLDER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
# The host whose keys known_hosts is given, and a key line as GitHub publishes one: its type, then its base64.
HOST = "github.com"
KEY = re.compile(r"[a-z0-9@.-]+ [A-Za-z0-9+/]+={0,3}")
KNOWN_HOSTS = "~/.ssh/known_hosts"
URLS = ("clone_url", "ssh_url")


class _Request(TypedDict):
    name: object
    url: str
    dest: str
    branch: str
    origins: list[str]


class _Asked(TypedDict):
    dir: str
    url: str
    depth: int
    jobs: int
    timeout: int
    pull: bool
    check: bool
    repos: list[dict[str, object]]
    known_hosts: list[str]


class Refused(Exception):
    """What the verb was asked is not what it takes: why."""


def remove(path: str) -> None:
    """Remove a file, a link or a folder at path; a link is removed, never followed."""
    if os.path.islink(path) or not os.path.isdir(path):
        os.unlink(path)
    else:
        shutil.rmtree(path)


def last_line(text: str) -> str:
    """Where git says what went wrong in text, its standard error: the lines up to its first of its own (fatal: or
    error:), with what a remote or ssh said before it, the progress line and git's advice (hint:) passed over, so
    that its reason is never the advice it adds before or after it; else the last non-empty line."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for at, line in enumerate(lines):
        if line.startswith(("fatal:", "error:")):
            return " ".join(each for each in lines[: at + 1] if not each.startswith(("Cloning into ", "hint:")))
    return lines[-1] if lines else ""


def git_run(argv: list[str], timeout: int) -> tuple[dict[str, object] | None, str]:
    """Run a git command: (None, its output), or ({rc, said}, "") where it failed or ran out of time."""
    import signal
    import subprocess

    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    # A group of its own, so one that runs out of time is ended with every helper git started.
    process = subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env=env,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout or None)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return {"rc": None, "said": f"took longer than {timeout} s"}, ""
    if process.returncode != 0:
        return {"rc": process.returncode, "said": last_line(stderr.decode(errors="replace"))}, ""
    return None, stdout.decode(errors="replace")


def clone(git: str, repo: _Request, depth: int, timeout: int) -> dict[str, object] | None:
    """Clone one repository into its partial folder, rename it into place, and fetch its submodules, as
    ansible.builtin.git does unless told not to; None, or what failed. A submodule that cannot be fetched is said and
    leaves the checkout, so the next run finds it there and goes on."""
    partial = repo["dest"] + PARTIAL
    argv = [git, "clone", "--quiet", "--branch", repo["branch"]]
    if depth > 0:
        argv += ["--depth", str(depth)]
    failure, _ = git_run([*argv, "--", repo["url"], partial], timeout)
    if failure:
        if os.path.lexists(partial):
            remove(partial)
        return {"name": repo["name"], **failure}
    os.rename(partial, repo["dest"])
    return _submodules(git, repo, timeout)


def _submodules(git: str, repo: _Request, timeout: int) -> dict[str, object] | None:
    if not os.path.exists(os.path.join(repo["dest"], ".gitmodules")):
        return None
    failure, _ = git_run([git, "-C", repo["dest"], "submodule", "update", "--quiet", "--init", "--recursive"], timeout)
    if failure:
        return {"name": repo["name"], "rc": failure["rc"], "said": f"its submodules: {failure['said']}"}
    return None


# A URL in the scp form git takes, [user@]host:path, which no scheme names.
SCP = re.compile(r"(?:[^@/:]+@)?([^/:]+):(?!//)(.+)")


def repository(url: str) -> tuple[str, str] | None:
    """A repository's URL as one key, whatever its spelling: the host and the path in lower case, as GitHub names
    them, a trailing .git and slashes aside, and https://, ssh:// or the scp form alike; None for no such URL."""
    url = url.strip()
    if "://" in url:
        try:
            parts = urllib.parse.urlsplit(url)
            host, path = parts.hostname or "", parts.path
        except ValueError:
            return None
    else:
        match = SCP.fullmatch(url)
        if match is None:
            return None
        host, path = match.groups()
    path = path.strip("/")
    path = path[: -len(".git")] if path.lower().endswith(".git") else path
    return (host.lower(), path.strip("/").lower()) if path.strip("/") else None


def _left(name: object, said: str) -> tuple[dict[str, object], bool]:
    """A checkout the pull leaves as it is, why: said in the run's report, never a failure."""
    return {"name": name, "rc": None, "said": said, "left": True}, False


def pull(git: str, repo: _Request, timeout: int) -> tuple[dict[str, object] | None, bool]:
    """A checkout that was there before brought to its default branch's tip by a fast-forward alone: (None or what
    stopped it, whether it moved). Only the repository the folder is itself, never one git finds around it or through a
    link, whose origin is the repository's own as its config holds it, in any spelling of its URL, and which is on the
    default branch. Fetched without a depth: a shallow checkout's fetch stops at its own boundary, where one with a
    depth would be grafted, and never fast-forwards."""
    dest, name = repo["dest"], repo["name"]
    if os.path.islink(dest):
        return _left(name, "its folder is a link")
    failure, top = git_run([git, "-C", dest, "rev-parse", "--show-toplevel"], timeout)
    if failure or os.path.realpath(top.strip()) != os.path.realpath(dest):
        return _left(name, "its folder is no checkout of its own")
    # As the config holds it: `remote get-url` would give it as an insteadOf rewrites it.
    failure, origin = git_run([git, "-C", dest, "config", "--get", "remote.origin.url"], timeout)
    if failure or repository(origin) is None or repository(origin) not in map(repository, repo["origins"]):
        return _left(name, "its origin is not this repository")
    failure, head = git_run([git, "-C", dest, "symbolic-ref", "-q", "HEAD"], timeout)
    if failure or head.strip() != f"refs/heads/{repo['branch']}":
        return _left(name, f"it is not on {repo['branch']}")
    failure, changes = git_run([git, "-C", dest, "status", "--porcelain", "--untracked-files=no"], timeout)
    if failure:
        return {"name": name, **failure}, False
    if changes.strip():
        return _left(name, "it has local changes, which a pull would put at risk")
    _, before = git_run([git, "-C", dest, "rev-parse", "HEAD"], timeout)
    failure, _ = git_run([git, "-C", dest, "fetch", "--quiet", "origin", repo["branch"]], timeout)
    if failure:
        return {"name": name, **failure}, False
    failure, _ = git_run([git, "-C", dest, "merge", "--ff-only", "--quiet", "FETCH_HEAD"], timeout)
    if failure:
        return _left(name, f"not a fast-forward: {failure['said']}")
    _, after = git_run([git, "-C", dest, "rev-parse", "HEAD"], timeout)
    moved = before.strip() != after.strip()
    if moved:
        failure = _submodules(git, repo, timeout)
        if failure:
            return failure, True
    return None, moved


def plan(repos: list[dict[str, object]], dest_dir: str, field: str) -> tuple[list[_Request], list[dict[str, object]]]:
    """Each repository as what to clone, or why it cannot be: (requests, refused)."""
    requests: list[_Request] = []
    refused: list[dict[str, object]] = []
    for repo in repos:
        name, full_name = repo.get("name", ""), repo.get("full_name") or repo.get("name", "")
        url, branch = repo.get(field), repo.get("default_branch")
        if not isinstance(name, str) or not FOLDER.fullmatch(name):
            refused.append({"name": full_name, "rc": None, "said": "its name is not a folder name"})
        elif not isinstance(url, str) or not url or not isinstance(branch, str) or not branch:
            refused.append({"name": full_name, "rc": None, "said": f"the listing gives no {field} or branch"})
        else:
            dest = os.path.join(dest_dir, name)
            origins = [one for one in (repo.get("clone_url"), repo.get("ssh_url")) if isinstance(one, str) and one]
            requests.append({"name": full_name, "url": url, "dest": dest, "branch": branch, "origins": origins})
    return requests, refused


def known_hosts(keys: list[str], check: bool) -> bool:
    """The account's known_hosts given each key line for github.com: whether it changed, or would."""
    path = os.path.expanduser(KNOWN_HOSTS)
    lines: list[str] = []
    if os.path.lexists(path):
        with open(path, "rb") as held:
            lines = held.read().decode("utf-8", "replace").splitlines()
    by_type = {key.split(" ")[0]: key for key in keys}
    kept: list[str] = []
    changed = False
    for line in lines:
        fields = line.split()
        other = len(fields) >= 3 and fields[0] == HOST and fields[1] in by_type
        if other and " ".join(fields[1:3]) != by_type[fields[1]]:
            changed = True  # another key of that type for github.com: replaced below
            continue
        kept.append(line)
    for key in keys:
        if not any(line.split()[:3] == [HOST, *key.split(" ")] for line in kept):
            kept.append(f"{HOST} {key}")
            changed = True
    if changed and not check:
        folder = os.path.dirname(path)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        partial = path + PARTIAL
        if os.path.lexists(partial):
            remove(partial)  # an earlier run's, or a link: removed, never followed
        descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as written:
            written.write("".join(f"{line}\n" for line in kept))
        os.chmod(partial, 0o600)
        os.replace(partial, path)
    return changed


def _held(asked: Mapping[str, object]) -> _Asked:
    """asked held to what the verb takes; Refused naming what is not."""
    folder = asked.get("dir")
    if not isinstance(folder, str) or not os.path.isabs(folder):
        raise Refused("dir is the projects folder, an absolute path")
    url = asked.get("url")
    if not isinstance(url, str) or url not in URLS:
        raise Refused(f"url is one of {', '.join(URLS)}")
    numbers: dict[str, int] = {}
    for name, least in (("depth", 0), ("jobs", 1), ("timeout", 0)):
        value = asked.get(name)
        if not isinstance(value, int) or isinstance(value, bool) or value < least:
            raise Refused(f"{name} is a whole number, {least} or more")
        numbers[name] = value
    flags: dict[str, bool] = {}
    for name in ("pull", "check"):
        flag = asked.get(name)
        if not isinstance(flag, bool):
            raise Refused(f"{name} is true or false")
        flags[name] = flag
    repos = asked.get("repos")
    if not isinstance(repos, list) or not all(isinstance(repo, dict) for repo in repos):
        raise Refused("repos is a list of repositories, each an object")
    keys = asked.get("known_hosts")
    if not isinstance(keys, list) or not all(isinstance(key, str) and KEY.fullmatch(key) for key in keys):
        raise Refused("known_hosts is a list of key lines, each its type and its base64")
    return {
        "dir": folder,
        "url": url,
        "depth": numbers["depth"],
        "jobs": numbers["jobs"],
        "timeout": numbers["timeout"],
        "pull": flags["pull"],
        "check": flags["check"],
        "repos": repos,
        "known_hosts": keys,
    }


def run(asked: _Asked, git: str) -> dict[str, object]:
    """What the verb does, or would where asked["check"]: its document."""
    folder, check = asked["dir"], asked["check"]
    there = os.path.isdir(folder)
    if not there and not check:
        return {"error": f"{folder} is not a folder"}
    requests, not_cloned = plan(asked["repos"], folder, asked["url"])
    changed_hosts = known_hosts(asked["known_hosts"], check) if asked["known_hosts"] else False
    leftovers = [request["dest"] + PARTIAL for request in requests if os.path.lexists(request["dest"] + PARTIAL)]
    if not check:
        for path in leftovers:
            remove(path)
    existing = [request for request in requests if os.path.lexists(request["dest"])]
    missing = [request for request in requests if not os.path.lexists(request["dest"])]
    cloned: list[object] = []
    pulled: list[object] = []
    not_pulled: list[dict[str, object]] = []
    left: list[dict[str, object]] = []
    if missing and not check:
        from concurrent.futures import ThreadPoolExecutor

        depth, timeout = asked["depth"], asked["timeout"]

        def clone_one(request: _Request) -> dict[str, object] | None:
            return clone(git, request, depth, timeout)

        with ThreadPoolExecutor(max_workers=min(asked["jobs"], len(missing))) as pool:
            outcomes = list(pool.map(clone_one, missing))
        for request, outcome in zip(missing, outcomes):
            if outcome:
                not_cloned.append(outcome)
            else:
                cloned.append(request["name"])
    elif missing:
        cloned = [request["name"] for request in missing]
    if asked["pull"] and not check:
        for request in existing:
            failure, moved = pull(git, request, asked["timeout"])
            if failure and failure.pop("left", False):
                left.append(failure)
            elif failure:
                not_pulled.append(failure)
            if moved:
                pulled.append(request["name"])
    return {
        "folder": there,
        "known_hosts": changed_hosts,
        "cloned": cloned,
        "skipped_existing": [request["name"] for request in existing],
        "leftovers": leftovers,
        "not_cloned": not_cloned,
        "pulled": pulled,
        "not_pulled": not_pulled,
        "left": left,
    }


def main(asked: Mapping[str, object]) -> None:
    """The verb, run with asked: one JSON document on standard output."""
    try:
        held = _held(asked)
    except Refused as refused:
        print(json.dumps({"error": str(refused)}), flush=True)
        return
    git = shutil.which("git")
    if git is None:
        print(json.dumps({"error": "git is not installed on the machine"}), flush=True)
        return
    print(json.dumps(run(held, git)), flush=True)
