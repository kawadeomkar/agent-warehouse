"""Carrying a git repository from this machine to its checkout on a VM: what git_sync_info reads at either end
(§7.18). Which files git does not track may go (select) is decided file by file, at any depth, each pattern asked of
git's own matcher (git ls-files --others --ignored -x), never of one written here. Every git command runs as git
--no-optional-locks; each function takes what runs a command as ``module``. Standard library and git only.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Collection, Iterable, Sequence
from typing import Any

from ansible.module_utils.git_checkouts import COMMIT, GIT_ENV, USERINFO  # pyrefly: ignore[missing-import]

# §7.18
NEVER = (
    ".vault_pass*",
    "**/group_vars/**/local*",
    "**/group_vars/**/.local*",
    "**/group_vars/**/vault*",
    "**/group_vars/**/.vault*",
    "**/group_vars/**/secret*",
    "**/group_vars/**/.secret*",
    "host_vars/",
    "hosts.y*ml",
    "hosts.json",
    "hosts.ini",
    "/hosts/",
    "inventory/**/hosts",
    "inventory/**/hosts.*",
    "inventory/**/*.ini",
    "inventory/**/*proxmox.y*ml",
    "local.y*ml",
    "local.json",
    "secret.y*ml",
    "secret.json",
    "secrets.y*ml",
    "secrets.json",
    "vault*.y*ml",
    "vault*.json",
    "proxmox-trust.pem",
    ".sessions/",
    ".logs/",
    ".cache/",
    ".aw/",
    "vault-key",
    "*.age",
    "/tests/unit/pve_schema.json",
)
# §7.18
CREDENTIALS = (
    ".env*",
    "*.pem",
    "*.key",
    "*.p12",
    "id_*",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "credentials*",
    "secret*",
    "*.tfstate*",
    "*.tfvars",
    ".aws/",
    ".ssh/",
    ".gnupg/",
    ".kube/",
)
DERIVED = (
    "node_modules/",
    ".venv/",
    "venv/",
    "__pycache__/",
    "*.pyc",
    "target/",
    "build/",
    "dist/",
    ".tox/",
    ".ansible/",
    ".molecule/",
    ".*_cache/",
    ".next/",
    ".gradle/",
    ".terraform/",
    ".vagrant/",
    ".DS_Store",
    "*.log",
)
INCLUDE_FILE = ".worktreeinclude"
VAULT_START = b"$ANSIBLE_VAULT;"
KEY_START = b"-----BEGIN "
# §7.18
AGE_STARTS = (b"age-encryption.org/v1", b"-----BEGIN AGE ENCRYPTED FILE-----")
AGE_KEY_LINE = re.compile(
    rb"^(?:\xef\xbb\xbf)?[ \t\"'-]*(?:(?:export[ \t]+)?[\w.-]+[ \t]*[=:][ \t]*[\"']?)?age-secret-key-", re.I | re.M
)
AGE_KEY_BYTES = 4096
WHY = {
    "never": "this project's own secrets and records, never carried",
    "secret": "it starts as a vault or a private key does",
    "tainted": "its folder holds a file that is never carried",
    "repository": "a repository inside the repository",
    "link": "a link, never followed",
    "name": "a control character, or no UTF-8, in its name",
    "credential": "a credential by its name, unless .worktreeinclude names it",
    "derived": "derived, unless .worktreeinclude names it",
    "excluded": "repo_sync_exclude",
    "decrypted": "committed as an Ansible vault, and decrypted here",
    "folder": "a folder here where git tracks a file or a submodule",
}
MAX_PATHSPECS = 2000
OPERATIONS = (
    ("MERGE_HEAD", "merge"),
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("REVERT_HEAD", "revert"),
    ("BISECT_LOG", "bisect"),
)


def git(module: Any, top: str, *args: str | bytes, data: str | bytes | None = None) -> tuple[int, bytes]:
    """git's exit code and its standard output as bytes, in ``top``."""
    rc, out, _ = module.run_command(
        ["git", "--no-optional-locks", "-C", top, *args],
        environ_update=GIT_ENV,
        expand_user_and_vars=False,
        encoding=None,
        data=data,
        binary_data=data is not None,
    )
    return rc, out


def text(module: Any, top: str, *args: str) -> str | None:
    """git's output as text, stripped, or None when it failed."""
    rc, out = git(module, top, *args)
    return out.decode("utf-8", "replace").strip() if rc == 0 else None


def names(out: bytes) -> list[bytes]:
    """The NUL-separated names of git's -z output, as bytes."""
    return [name for name in out.split(b"\0") if name]


def plain(name: bytes) -> str | None:
    """A name as text, or None for one with a control character or that is not UTF-8: it is said in a report, written
    to rsync's list one a line, and macOS's rsync has no --from0."""
    try:
        decoded = name.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if re.search(r"[\x00-\x1f\x7f]", decoded) else decoded


def listed(
    module: Any, top: str, *args: str, which: str = "--others", paths: Sequence[bytes] | None = None
) -> set[bytes]:
    """The files git does not track in ``top`` that ``args`` select, as bytes: a repository inside it (a worktree, a
    clone, a submodule not yet added) is one name ending in /, and git never looks inside. With ``which`` --cached,
    the index's files instead. With ``paths``, only under those names, each taken as it is spelled: git then never
    walks the rest of the tree."""
    if paths is not None and not paths:
        return set()
    within = ["--", *paths] if paths else []
    rc, out = git(
        module, top, "-c", "core.ignoreCase=true", "--literal-pathspecs", "ls-files", "-z", which, *args, *within
    )
    if rc != 0:
        module.fail_json(msg=f"git could not list the files of {top}.")
    return set(names(out))


def matching(
    module: Any, top: str, patterns: Sequence[str], which: str = "--others", paths: Sequence[bytes] | None = None
) -> set[bytes]:
    """Which files git does not track in ``top`` (or with --cached, of its index) git's own matcher matches to
    ``patterns``, as bytes; with ``paths``, only under those."""
    if not patterns:
        return set()
    excludes = [f"--exclude={pattern}" for pattern in patterns]
    return listed(module, top, "--ignored", *excludes, which=which, paths=paths)


def secret_by_its_start(path: str | bytes) -> bool:
    """Whether a file starts as an Ansible vault, a private key or an age file does, or holds a line of an age identity
    (AGE_KEY_LINE) in its first AGE_KEY_BYTES, whatever its name."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(AGE_KEY_BYTES)
    except OSError:
        return False
    first = head.split(b"\n", 1)[0]
    return (
        first.startswith((VAULT_START, *AGE_STARTS))
        or (first.startswith(KEY_START) and b"PRIVATE KEY" in first)
        or AGE_KEY_LINE.search(head) is not None
    )


FORBIDDEN_PARTS = ("", ".", "..", ".git")


def plain_path(path: str) -> bool:
    """Whether ``path`` is one a sync writes at: relative, its parts plain, never into .git, no control character."""
    parts = path.split("/")
    return (
        bool(path)
        and not path.startswith("/")
        and not any(part in FORBIDDEN_PARTS for part in parts)
        and not any(ord(char) < 32 or ord(char) == 127 for char in path)
    )


def entry_index(entries: Iterable[bytes]) -> Callable[[bytes], bytes]:
    """What gives the entry git lists a name under: the outermost wholly ignored, or wholly new, folder of ``entries``
    that holds it - git lists a new folder and an ignored one inside it both, and the outer is the unit - or the name
    itself. By the name's own folders, one lookup each. The folders it knows are its ``folders``."""
    folders = frozenset(entry for entry in entries if entry.endswith(b"/"))

    def entry_of(name: bytes) -> bytes:
        end = name.find(b"/")
        while end != -1:
            if name[: end + 1] in folders:
                return name[: end + 1]
            end = name.find(b"/", end + 1)
        return name

    entry_of.folders = folders  # pyrefly: ignore[missing-attribute]
    return entry_of


def holding(names: Iterable[bytes], folders: Collection[bytes]) -> set[bytes]:
    """Which of ``folders`` (each ending in /) hold one of ``names``, at any depth: by each name's own folders."""
    found: set[bytes] = set()
    for name in names:
        end = name.find(b"/")
        while end != -1:
            if name[: end + 1] in folders:
                found.add(name[: end + 1])
            end = name.find(b"/", end + 1)
    return found


def _has_include(top: str) -> bool:
    include = os.path.join(top, INCLUDE_FILE)
    return os.path.isfile(include) and not os.path.islink(include)


def _matched(
    module: Any, top: str, exclude: Iterable[str] | None, which: str, paths: Sequence[bytes] | None = None
) -> tuple[set[bytes], set[bytes], set[bytes], set[bytes], set[bytes]]:
    """Each list's matches among ``which``'s files, under ``paths``: (never, credentials, derived, excluded, named)."""
    named: set[bytes] = set()
    if _has_include(top):
        named = listed(module, top, "--ignored", f"--exclude-from={INCLUDE_FILE}", which=which, paths=paths)
    return (
        matching(module, top, NEVER, which, paths),
        matching(module, top, CREDENTIALS, which, paths),
        matching(module, top, DERIVED, which, paths),
        matching(module, top, list(exclude or ()), which, paths),
        named,
    )


def wholly_derived(module: Any, top: str, entries: Collection[bytes]) -> set[bytes]:
    """The folders of ``entries`` every file of which is derived (a node_modules/, a .venv/), as git's matcher says:
    left whole, so never listed file by file - but for one that is wholly of tier 0 too (a .logs/ of *.log files),
    whose files are said as never carried. None while a .worktreeinclude could name a file inside one."""
    folders = sorted(entry for entry in entries if entry.endswith(b"/"))
    if not folders or len(folders) > MAX_PATHSPECS or _has_include(top):
        return set()

    def whole(patterns: Sequence[str]) -> set[bytes]:
        excludes = [f"--exclude={pattern}" for pattern in patterns]
        return listed(module, top, "--ignored", "--directory", *excludes, paths=folders)

    return set(folders) & whole(DERIVED) - whole(NEVER)


def select(
    module: Any, top: str, ignored_too: bool, exclude: Iterable[str] | None, staged: Iterable[bytes] = ()
) -> tuple[dict[bytes, tuple[str, str]], Callable[[bytes], bytes], set[bytes], set[bytes]]:
    """Which files git does not track in ``top`` may go: {name: (verdict, why)}, by name as bytes, each verdict
    "carried", "left" or "never" and ``why`` a key of WHY ("" when carried); entry_index's entry_of; the files of tier 1
    a .worktreeinclude let through; and the new names. The ignored ones only with ``ignored_too``; ``staged`` asked of
    the index. Tier 0 never; a repository, a link or a name not said, tier 1 and ``exclude``, left (§7.18)."""
    entries = listed(module, top, "--exclude-standard", "--directory")
    if ignored_too:
        entries |= listed(module, top, "--ignored", "--exclude-standard", "--directory")
    few = len(entries) <= MAX_PATHSPECS
    skipped = wholly_derived(module, top, entries) if few else set()
    within = sorted(entries - skipped) if few else None
    new = listed(module, top, "--exclude-standard", paths=within)
    ignored = listed(module, top, "--ignored", "--exclude-standard", paths=within) if ignored_too else set()
    never, credentials, derived, excluded, named = _matched(module, top, exclude, "--others", within)
    given = set(staged)
    if given:
        others = (never, credentials, derived, excluded, named)
        cached = _matched(module, top, exclude, "--cached")
        never, credentials, derived, excluded, named = (
            found | (more & given) for found, more in zip(others, cached, strict=True)
        )
        new |= given
    verdicts: dict[bytes, tuple[str, str]] = {}
    for name in sorted(ignored | new):
        path = os.path.join(top.encode(), name)
        if name.endswith(b"/"):
            verdicts[name] = ("left", "repository")
        elif plain(name) is None:
            verdicts[name] = ("left", "name")
        elif name in never:
            verdicts[name] = ("never", "never")
        elif os.path.islink(path):
            # §7.18
            verdicts[name] = ("carried", "") if name in new else ("left", "link")
        elif name in credentials and name not in named:
            verdicts[name] = ("left", "credential")
        elif name in derived and name not in named:
            verdicts[name] = ("left", "derived")
        elif name in excluded:
            verdicts[name] = ("left", "excluded")
        else:
            verdicts[name] = ("carried", "")
    entry_of = entry_index(entries)
    of = {name: entry_of(name) for name in verdicts}
    carrying = {of[name] for name, (verdict, _) in verdicts.items() if verdict == "carried"}
    for name, (verdict, why) in list(verdicts.items()):
        if verdict != "never" and why not in ("repository", "name", "link") and of[name] in carrying:
            if secret_by_its_start(os.path.join(top.encode(), name)):
                verdicts[name] = ("never", "secret")
    tainted = {of[name] for name, (verdict, _) in verdicts.items() if verdict == "never"}
    for name, (verdict, _) in list(verdicts.items()):
        if verdict == "carried" and of[name].endswith(b"/") and of[name] in tainted:
            verdicts[name] = ("left", "tainted")
    for entry in skipped:
        verdicts[entry] = ("left", "derived")
    return verdicts, entry_of, named & credentials, new


def operation(module: Any, top: str) -> str:
    """What git has under way in ``top``'s worktree - a merge, a rebase, a cherry-pick, a revert, a bisect - or ""."""
    for marker, what in OPERATIONS:
        path = text(module, top, "rev-parse", "--git-path", marker)
        if path and os.path.lexists(os.path.join(top, path)):
            return what
    return ""


def refs(module: Any, top: str, prefix: str) -> dict[str, str]:
    """{name: object} of the refs under ``prefix`` (refs/heads/), each name without it."""
    rc, out = git(module, top, "for-each-ref", "--format=%(refname)%00%(objectname)", prefix)
    found: dict[str, str] = {}
    for line in out.decode("utf-8", "replace").splitlines() if rc == 0 else ():
        ref, _, object_id = line.partition("\0")
        if ref.startswith(prefix) and COMMIT.fullmatch(object_id):
            found[ref[len(prefix) :]] = object_id
    return found


def head(module: Any, top: str) -> dict[str, str]:
    """The branch HEAD is on ("" when detached or unborn) and its commit ("" when unborn)."""
    return {
        "branch": text(module, top, "symbolic-ref", "--quiet", "--short", "HEAD") or "",
        "commit": text(module, top, "rev-parse", "--verify", "--quiet", "HEAD^{commit}") or "",
    }


def checkout(module: Any, path: str) -> dict[str, Any]:
    """What any sync reads of a checkout: whether ``path`` is in one, and is its top level (``at_top``: a project's
    folder on the VM inside some other repository is no checkout of its own), its top level, origin and whether it is
    shallow, HEAD, and the commit of every ref, which a send leaves out of what it carries."""
    found: dict[str, Any] = {"git": False, "at_top": False, "toplevel": "", "origin": "", "shallow": False}
    found.update(head={"branch": "", "commit": ""}, tips=[])
    if not os.path.isdir(path):
        return found
    toplevel = text(module, path, "rev-parse", "--show-toplevel")
    if not toplevel:
        return found
    origin = text(module, path, "config", "--get-all", "remote.origin.url") or ""
    found.update(
        git=True,
        at_top=os.path.realpath(path) == os.path.realpath(toplevel),
        toplevel=toplevel,
        # §7.18
        origin=USERINFO.sub(r"\1", origin.splitlines()[0]) if origin else "",
        shallow=text(module, path, "rev-parse", "--is-shallow-repository") == "true",
        head=head(module, toplevel),
    )
    rc, out = git(module, toplevel, "for-each-ref", "--format=%(objectname) %(*objectname)")
    tips: set[str] = set()
    for line in out.decode("utf-8", "replace").splitlines() if rc == 0 else ():
        tips.update(word for word in line.split() if COMMIT.fullmatch(word))
    found["tips"] = sorted(tips)
    return found


# §7.18
SENT = "refs/agent-warehouse/sent/"
RECORD = "refs/agent-warehouse/sync/heads/"
RECORD_DETACHED = "refs/agent-warehouse/sync/detached"


_REFUSED = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]|\.\.|@\{")


def ref_name(ref: str) -> bool:
    """Whether git takes ``ref`` (refs/heads/main) as a ref's full name, by check-ref-format's rules, in this process:
    no component empty, starting with a dot or ending .lock; no .., @{, control character, space, ~ ^ : ? * [ or \\;
    not ending with a dot, and not @ alone."""
    parts = ref.split("/")
    return (
        len(parts) >= 2
        and not _REFUSED.search(ref)
        and not ref.endswith(".")
        and ref != "@"
        and all(part and not part.startswith(".") and not part.endswith(".lock") for part in parts)
    )


def branch_name(name: str) -> bool:
    """Whether ``name`` is a branch's name a sync writes as one: a ref's under refs/heads/, never HEAD, and never one
    that a command could read as an option."""
    return name != "HEAD" and not name.startswith("-") and ref_name(f"refs/heads/{name}")


def branch_row(there: str, record: str, sent: str, behind: bool = False, ahead: bool = False) -> str:
    """What a sync does with a branch on the VM, the first row that fits (§7.18): "create" where the VM has none;
    "same" at ``sent`` already; "move" where the last sync left it (``record``), to ``sent`` wherever that is now;
    "forward" where it is an ancestor of ``sent`` (``behind``); "ahead" where ``sent`` is one of it (``ahead``), left;
    "own" otherwise, left and said. "move" comes first: after a reset back here, the VM's branch follows."""
    if not there:
        return "create"
    if there == sent:
        return "same"
    if record and there == record:
        return "move"
    if behind:
        return "forward"
    if ahead:
        return "ahead"
    return "own"


# §7.18
EXCLUDE_BEGIN = "# >>> agent-warehouse repository sync: the files it carried that git ignores here"
EXCLUDE_END = "# <<< agent-warehouse repository sync"


def file_verdict(there: str | None, tracked: bool, ours: Collection[str], sent: str) -> str:
    """What a sync does with one file at a path of the VM's checkout (§7.18), ``there`` the digest of the plain file
    there ("" for nothing, None for a link or a folder) and ``sent`` of what was sent: "tracked" where git tracks the
    path there, left; "write" where nothing is there, or what is there is a digest of ``ours`` and differs; "unchanged"
    where it is what was sent; "left" otherwise, counted."""
    if tracked:
        return "tracked"
    if there == "":
        return "write"
    if there is None:
        return "left"
    if there == sent:
        return "unchanged"
    return "write" if there in ours else "left"


def exclude_line(path: str) -> str:
    """``path`` as one anchored line of a .gitignore that matches that file alone: what the syntax reads specially -
    a backslash, *, ?, [, a leading ! or #, trailing spaces - escaped."""
    escaped = re.sub(r"([\\*?\[])", r"\\\1", path)
    if escaped.endswith(" "):
        escaped = escaped[:-1] + "\\ "
    return "/" + escaped


def exclude_text(text: str, paths: Collection[str]) -> str:
    """The exclude file's ``text`` with the sync's block holding one line for each of ``paths``, or no block for none;
    everything outside the block as it was."""
    lines = text.splitlines()
    kept: list[str] = []
    inside = False
    for line in lines:
        if line == EXCLUDE_BEGIN:
            inside = True
            continue
        if line == EXCLUDE_END and inside:
            inside = False
            continue
        if not inside:
            kept.append(line)
    if paths:
        kept += [EXCLUDE_BEGIN, *(exclude_line(path) for path in sorted(paths)), EXCLUDE_END]
    return "\n".join(kept) + ("\n" if kept else "")
