"""`code`'s repository sync (cards G53 to G56; §16.4): what it carries from the folder `aw` was started in
(cli/started.py's source) to the VM's checkout of the same repository. The decisions are repo_sync.py's; the reads are
git_sync_info, run by the helper here and on the VM; the refs go by git send-pack, the files of the changes not
committed and the ignored ones by rsync into the sync's mirror there, and git_sync_apply, run there, alone
writes in the checkout. Nothing it meets fails the run: it is said, and the window opens."""

from __future__ import annotations

import os
import posixpath
import re
import shlex
import stat
from collections.abc import Mapping, Sequence
from typing import Any

from .. import repo_sync, sessions
from ..fleet import paths
from ..schema import printer
from ..ssh import runner
from ..text import one_line, plain_text, plural
from . import handoff, report

SIZE = "256M"
SUBDIR = "repo-sync"
MIRROR = "tree"
FLEET_S = "aw's fleet home, never carried"
MATTER = "repository"
VERB = "git_sync_info"
APPLY = "git_sync_apply"
ELSEWHERE = "elsewhere"
DIRECTORY = re.compile(r"/[A-Za-z0-9._/-]+")
RECEIVE_PACK = "/usr/bin/git-receive-pack"
REPO_DIR = """set -u
d=$1
for p in "$d" "$d/$2" "$d/$2/tree"; do
  if [ -L "$p" ] || { [ -e "$p" ] && [ ! -d "$p" ]; }; then echo refused; exit 0; fi
done
for p in "$d/$2/manifest.json" "$d/$2/manifest.json.tmp"; do
  if [ -L "$p" ] || [ -d "$p" ]; then echo refused; exit 0; fi
done
mkdir -p -- "$d/$2"
chmod 0700 -- "$d/$2"
echo ok
"""
COMMANDS = {"repo-dir": REPO_DIR}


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


def ssh_line(target: runner.Target) -> str:
    """The run's own ssh line to target as the engine's rsync has it (handoff's), the hop among its options, but for
    the address and the command, which git adds: each word quoted for the shell git runs GIT_SSH_COMMAND through."""
    return shlex.join([target.ssh, *runner.options(target), "-l", target.account, "-p", str(target.port)])


def send_command(
    source: str, target: runner.Target, folder: str, environ: Mapping[str, str]
) -> tuple[list[str], dict[str, str]]:
    """git send-pack's argv and environment, from source here into folder, the VM's checkout, over ssh_line(target):
    never git push, and the refs on its standard input. ValueError where folder is no plain absolute path."""
    if not repo_sync._PLAIN_PATH.fullmatch(folder) or "/../" in f"{folder}/" or "/./" in f"{folder}/":
        raise ValueError(f"{plain_text(folder)} is no plain absolute path a send could go to")
    argv = ["git", "--no-optional-locks", "-C", source, "send-pack", "--force", "--stdin",
            f"--receive-pack={RECEIVE_PACK}", f"{target.address}:{folder}"]  # fmt: skip
    extra = {
        "GIT_SSH_COMMAND": ssh_line(target),
        "GIT_SSH_VARIANT": runner.SSH_PROGRAM,
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
    }
    return argv, {**environ, **extra}


def fleet_s_out(selected: Mapping[str, Any], source: str, home: paths.Home) -> dict[str, Any]:
    """selected, git_sync_info's selection of source, with each file and link in the run's fleet home taken out by its
    place (paths.holds), never by its name, and said left under FLEET_S: by its git entry where all of the entry is
    the fleet's, else by its path."""
    found = dict(selected)
    changes = dict(found.get("changes") or {})
    files, links = list(found.get("files") or []), list(changes.get("links") or [])
    if not (files or links):
        return found
    known: dict[str, bool] = {}

    def held(path: str) -> bool:
        if path not in known:
            known[path] = paths.holds(home, posixpath.join(source, path))
        return known[path]

    out = {str(item["path"]) for item in [*files, *links] if held(str(item["path"]))}
    if not out:
        return found
    left: dict[str, list[int]] = {}
    for item in [*files, *links]:
        path = str(item["path"])
        if path in out:
            entry = str(item.get("entry") or path)
            left.setdefault(entry if entry != path and held(entry) else path, []).append(int(item.get("size") or 0))
    found["files"] = [item for item in files if str(item["path"]) not in out]
    changes.update({key: [name for name in changes.get(key) or [] if name not in out] for key in ("modified", "new")})
    changes["links"] = [item for item in links if str(item["path"]) not in out]
    found["changes"] = changes
    found["included"] = [name for name in found.get("included") or [] if name not in out]
    said = [
        {"path": path, "why": FLEET_S, "files": len(sizes), "repositories": 0, "size": sum(sizes)}
        for path, sizes in sorted(left.items())
    ]
    found["left"] = [*(found.get("left") or []), *said]
    return found


def touch_command(source: str, places: Sequence[str]) -> list[str]:
    """git rev-list of source, the refs and the VM's tips (^<commit>) on its stdin: the newest commit to be sent that
    touches one of places, each a literal path from source."""
    return ["git", "--no-optional-locks", "--literal-pathspecs", "-C", source, "rev-list", "-1", "--ignore-missing",
            "--stdin", "--", *places]  # fmt: skip


def as_read(source: str, files: Sequence[str], stamps: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """files of source split by whether each is still the plain file of the size and time the read saw (stamps):
    those that are, and those changed or gone since, which go on a later run."""
    kept: list[str] = []
    changed: list[str] = []
    for path in files:
        try:
            found = os.lstat(posixpath.join(source, path))
            size, mtime = (int(value) for value in stamps[path])
        except (OSError, KeyError, TypeError, ValueError):
            changed.append(path)
            continue
        same = stat.S_ISREG(found.st_mode) and found.st_size == size and int(found.st_mtime) == mtime
        (kept if same else changed).append(path)
    return kept, changed


def changed_said(changed: Sequence[str], ignored: Sequence[str]) -> str:
    """What is said of the files changed here after the read (changed), the ignored ones among them first."""
    said = ""
    for names, what, of in (
        (sorted(path for path in changed if path in ignored), "ignored file", ""),
        (sorted(path for path in changed if path not in ignored), "file", " of the changes not committed"),
    ):
        if not names:
            continue
        shown = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
        went = "it was not carried and goes" if len(names) == 1 else "they were not carried and go"
        said += f" {plural(len(names), what)}{of} changed here after the read, so {went} on the next run: {shown}."
    return said


def applied_asked(plan: Mapping[str, Any], folder: str, directory: str) -> dict[str, object]:
    """What git_sync_apply is given for plan, directory the sync's own there: its branches, tags, head, session_branch
    and upstreams; its tree, whether it may be brought, why not, and its changes; its files (plan's files), each in the
    mirror with the size and time the read saw, the ignored ones among them, and those gone or no longer ignored."""
    tree = plan.get("tree") or {}
    ignored = [str(path) for path in plan.get("ignored") or []]
    files = [str(path) for path in plan.get("files") or []]
    stamps = plan.get("stamps") or {}
    links = [{"path": str(link["path"]), "target": str(link["target"])} for link in tree.get("links") or []]
    return {
        "checkout": folder,
        "manifest": f"{directory}/manifest.json",
        "source": str(plan["source"]),
        "branches": dict(plan.get("branches") or {}),
        "tags": dict(plan.get("tags") or {}),
        "head": dict(plan.get("head") or {}),
        "session_branch": str(plan.get("session_branch") or ""),
        "tree": {
            "bring": bool(tree.get("bring")),
            "why": str(tree.get("why") or ""),
            **{key: [str(path) for path in tree.get(key) or []] for key in ("modified", "deleted", "new")},
            "links": links,
        },
        "upstreams": dict(plan.get("upstreams") or {}),
        "mirror": f"{directory}/{MIRROR}",
        "stamps": {path: list(stamps[path]) for path in files if path in stamps},
        "ignored": ignored,
        "gone": [str(path) for path in plan.get("gone") or []],
        "unignored": [str(path) for path in plan.get("unignored") or []],
    }


def sending(plan: Mapping[str, Any], vm: str) -> str:
    """What is said before send-pack starts, which shows nothing while it sends."""
    return (
        f"Sending {len(plan['refs'])} of {plan['source']}'s branches and tags to {vm},"
        f" {repo_sync._size(int(plan.get('send_bytes') or 0))} of git objects it lacks: repo_sync: false sends none,"
        " repo_sync_max_size bounds it."
    )


LISTS = {
    "branches": ("created", "moved", "same", "ahead", "own", "upstream", "in_use", "missing"),
    "tags": ("created", "differ"),
    "files": ("written", "unchanged", "left", "missing", "removed", "failed"),
}
TREE = {"brought": bool, "why": str, "reason": str, "head": str, "changes": int, "late": list}


def _names_only(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(each, str) for each in value)


def answered(applied: object) -> bool:
    """Whether what git_sync_apply answered is, whole, one repo_sync_said reads: each list of names in its branches,
    tags and files, its tree's flag, words, count and late names, and its error."""
    if not isinstance(applied, Mapping) or not isinstance(applied.get("error"), str):
        return False
    if not all(isinstance(applied.get(part), Mapping) for part in (*LISTS, "tree")):
        return False
    if not all(_names_only(applied[part].get(key)) for part, keys in LISTS.items() for key in keys):
        return False
    tree = applied["tree"]
    if not all(type(tree.get(key)) is kind for key, kind in TREE.items()):
        return False
    return _names_only(tree["late"]) and tree["changes"] >= 0


def _stage(sent: Mapping[str, object]) -> str:
    if not sent:
        return ""
    if sent.get("rc") == 0:
        return "after git send-pack sent its refs, "
    words = one_line(str(sent.get("words") or ""), 200) or f"exit {sent.get('rc')}"
    return f"after git send-pack failed ({words.rstrip('.')}), "


def _left(stopped: handoff.Stopped, project: str) -> str:
    if stopped.refused:
        return f"{project} there was left as the apply left it"
    return f"what the apply changed in {project} there, if it ran, is not known"


def _why(result: runner.Result) -> str:
    if isinstance(result, runner.Done):
        return one_line(result.said, 300) or f"it ended with exit {result.status}"
    return one_line(getattr(result, "said", "") or getattr(result, "why", "") or "it did not answer", 300)


def _repo(document: Mapping[str, Any]) -> dict[str, Any]:
    found = document.get("repo")
    return dict(found) if isinstance(found, Mapping) else {}


class Sync:
    """One run's repository sync, for opening (engine/code.py's Opening): read after the alias, carried after the
    session copies, and said there."""

    def __init__(self, opening: Any) -> None:
        self.opening = opening
        self.on = on(opening.settings, opening.asked)
        self.plan: dict[str, Any] = {}
        self.text = ""
        self.folder = self.project = self.files_dir = self.root = ""
        self.found: dict[str, Any] | None = None
        self.session_carried = False
        self.applied: dict[str, Any] | None = None

    def _stopped(self, stopped: handoff.Stopped) -> str:
        source, project = folder_of(self.opening.asked), self.project
        return f"{stopped.sentence.rstrip('.')}, so nothing of {source} was carried to {project} there (repo_sync)."

    async def match(self, folder: str, root: str, files_dir: str) -> None:
        """The match, once: the source read here and folder, the VM's checkout under root, read there with the
        manifest in files_dir, and repo_sync_match's word on them, kept for read; a read that fails kept as what read
        says. Nothing is written."""
        if not self.on or self.found is not None:
            return
        self.folder, self.project, self.root, self.files_dir = folder, posixpath.basename(folder), root, files_dir
        self.found = {}
        opening = self.opening
        vm, helper = str(opening.asked.name), opening.handoff
        try:
            here = _repo(await helper.helper_here(VERB, {"path": folder_of(opening.asked)}))
            there: dict[str, Any] = {}
            if here.get("git"):
                manifest = f"{files_dir}/{SUBDIR}/{self.project}/manifest.json"
                there = _repo(await helper.helper_there(VERB, {"path": folder, "manifest": manifest}, handoff.READING))
                there.update({key: _names(there, key, folder, vm) for key in ("carried", "tips")})
        except handoff.Stopped as stopped:
            self.text = self._stopped(stopped)
            return
        match = repo_sync.repo_sync_match(here, there, self.project, vm, folder, elsewhere(opening.asked))
        self.found = {"here": here, "there": there, "match": match}

    def carries(self, toplevel: str, branch: str) -> bool:
        """Whether the sync carries --session's repository, kept as session_carried: matched from toplevel, the
        session's checkout here, on branch, its branch, with a directory to keep it in and from no folder of aw's fleet,
        every condition its writes run under that the match knows (§16.4)."""
        found = self.found or {}
        match, head = found.get("match") or {}, (found.get("here") or {}).get("head") or {}
        source = str(match.get("source") or "")
        self.session_carried = (
            bool(match.get("sync") and toplevel and branch)
            and source == toplevel
            and head.get("branch") == branch
            and not directory_said(self.files_dir, self.root, self.project)
            and not paths.holds(self.opening.host.home, source)
        )
        return self.session_carried

    def unmoved(self, session: str, branch: str, commit: str) -> str:
        """Where the sync carries --session's repository: why its checkout there is not on branch at commit after the
        carry, which ends the run before claude resumes; "" where it is, or the sync does not carry the session."""
        tree = (self.applied or {}).get("tree") or {}
        if not self.session_carried or (tree.get("brought") and tree.get("head") == commit):
            return ""
        why = plain_text(str(tree.get("why") or "")).rstrip(".") or "the sync did not move it"
        return (
            f"{self.folder} on {self.opening.asked.name} was not brought to {branch} at {commit[:12]}, where session"
            f" {session} is here: {why}."
        )

    async def read(self, settled: Mapping[str, Any]) -> None:
        """The match, where the session's read did not make it, the selection and the estimate, each where the one
        before allows, kept for the carry; why nothing is carried said under MATTER, a read that fails too, never the
        run's end. Nothing is written."""
        if not self.on:
            return
        opening = self.opening
        await self.match(str(settled["target"]), str(settled["root"]), str(settled["files_dir"]))
        if not self.text:
            try:
                self.text = await self._read()
            except handoff.Stopped as stopped:
                self.text = self._stopped(stopped)
        if self.text:
            line = next_line(self.plan, opening, self.project, None)
            report.say(opening.ctx, opening.machine, MATTER, self.text, line)

    async def _read(self) -> str:
        opening = self.opening
        values, helper, project = opening.settings, opening.handoff, self.project
        found = self.found or {}
        there, match = found["there"], found["match"]
        if not match["sync"]:
            return str(match["said"])
        unkept = directory_said(self.files_dir, self.root, project)
        if unkept:
            return unkept
        if paths.holds(opening.host.home, str(match["source"])):
            return (
                f"{match['source']} lies in the folders of aw's fleet, whose files never go to a VM, so nothing of it"
                f" was carried to {project} there (repo_sync)."
            )
        asked = {
            "path": match["source"],
            "select": True,
            "ignored": values.get("repo_sync_ignored") is not False and not opening.asked.agent,
            "exclude": [str(each) for each in values.get("repo_sync_exclude") or ()],
            "previous": list(there.get("carried") or []),
        }
        selected = _repo(await helper.helper_here(VERB, asked))
        selected = fleet_s_out(selected, str(match["source"]), opening.host.home)
        refs = repo_sync.repo_sync_sources(selected)
        touched = await self.fleet_s_sent(str(match["source"]), refs, list(there.get("tips") or []))
        if touched:
            return (
                f"{touched}, whose files never go to a VM, so nothing of {match['source']} was carried to {project}"
                " there (repo_sync)."
            )
        size: dict[str, Any] = {}
        if refs:
            estimate = {"refs": refs, "known": list(there.get("tips") or [])}
            size = _repo(await helper.helper_here(VERB, {"path": match["source"], "estimate": estimate}))
        session = (helper.plan.get("session") or {}).get("branch", "")
        session = session if opening.asked.session and not self.session_carried else ""
        cap = sessions.claude_sessions_cap(values.get("repo_sync_max_size", SIZE))
        self.plan = repo_sync.repo_sync_plan(selected, match, cap, int(size.get("bytes") or 0), str(session), there)
        return ""

    async def carry(self) -> None:
        """Where the read settled a sync: its directory on the VM made (0700), the branches and tags sent, the apply
        run there as the account, and what it did said under MATTER with NEXT STEPS' line by its reason; what stops
        it said there, never the run's end."""
        if not self.plan.get("sync"):
            return
        opening, plan, project = self.opening, self.plan, self.project
        vm, source = str(opening.asked.name), str(plan["source"])
        applied: dict[str, Any] | None = None
        try:
            text, applied = await self._carry(vm, source)
        except handoff.Stopped as stopped:
            text = f"{stopped.sentence.rstrip('.')}, so nothing of {source} was carried to {project} there (repo_sync)."
        self.applied = applied
        report.say(opening.ctx, opening.machine, MATTER, text, next_line(plan, opening, project, applied))

    async def _carry(self, vm: str, source: str) -> tuple[str, dict[str, Any] | None]:
        opening, plan, project = self.opening, self.plan, self.project
        directory = f"{self.files_dir}/{SUBDIR}/{project}"
        look = await self.on_machine("repo-dir", [f"{self.files_dir}/{SUBDIR}", project])
        if not (isinstance(look, runner.Done) and look.status == 0 and look.lines[-1:] in (("ok",), ("refused",))):
            raise handoff.Stopped(f"{directory} on {vm} could not be looked at: {_why(look)}.", refused=False)
        if look.lines[-1] == "refused":
            return (
                f"{directory} on {vm}, its manifest or its mirror ({MIRROR}), is a link or no folder: code writes only"
                f" in a directory of its own, never where a link leads, so nothing of {source} was carried to {project}"
                " there (repo_sync)."
                " Move it away, then run this again.",
                None,
            )
        sent: dict[str, object] = {}
        if plan.get("send"):
            report.say(opening.ctx, opening.machine, MATTER, sending(plan, vm), "")
            status, words = await self.send(plan["refs"])
            sent = {"rc": status, "words": words}
        stamps, ignored = plan.get("stamps") or {}, [str(path) for path in plan.get("ignored") or []]
        kept, changed = as_read(source, [str(path) for path in plan.get("files") or []], stamps)
        files: dict[str, object] = {}
        if kept:
            status, words = await self.send_files(kept, f"{directory}/{MIRROR}")
            files = {"files_rc": status, "files_words": words}
            kept, late = as_read(source, kept, stamps)
            changed = [*changed, *late]
        carried = {**plan, "files": kept, "ignored": [path for path in ignored if path in kept]}
        asked = applied_asked(carried, self.folder, directory)
        try:
            applied = await opening.handoff.helper_there(APPLY, asked, handoff.READING)
        except handoff.Stopped as stopped:
            return f"{stopped.sentence.rstrip('.')}, {_stage(sent)}so {_left(stopped, project)} (repo_sync).", None
        if not answered(applied):
            return (
                f"What {APPLY} on {vm} answered is no answer code reads, so what it carried to {project} there is not"
                " said (repo_sync).",
                None,
            )
        said = repo_sync.repo_sync_said(plan, vm, project, applied, {**sent, **files})
        return said + changed_said(changed, ignored), applied

    async def on_machine(self, name: str, words: Sequence[str]) -> runner.Result:
        """The script COMMANDS names, given words, run on the VM as its account."""
        opening = self.opening
        command, environ = ["sh", "-c", COMMANDS[name], "sh", *words], dict(opening.host.environ)
        return await runner.run(opening.ctx.job, opening.reached, command, None, handoff.QUICK, environ)

    async def send_files(self, files: Sequence[str], mirror: str) -> tuple[int, str]:
        """files, of the plan's source, sent by the handoff's rsync into mirror on the VM, each line ./<path>, since
        rsync takes a line that starts with # or ; for a comment: its exit status and what it said, line by line."""
        lines = [f"./{path}" for path in files]
        return await self.opening.handoff.rsync(lines, str(self.plan["source"]), mirror, lines=True)

    async def fleet_s_sent(self, source: str, refs: Sequence[str], tips: Sequence[str]) -> str:
        """Why no ref of source may be sent, "" where none may touch the places of the run's fleet home in it
        (paths.paths_in): a commit to be sent that touches one, or a check that could not be made."""
        home = self.opening.host.home
        if not refs or not paths.lies_in(home, source):
            return ""
        places = paths.paths_in(home, source)
        if places is None:
            return f"aw's fleet home ({home.root}) lies in {source} by another path, so no commit could be checked"
        lines = [*refs, *(f"^{tip}" for tip in tips if re.fullmatch(r"[0-9a-f]{40,64}", str(tip)))]
        status, out = await self.git_here(touch_command(source, places), "\n".join(lines))
        if status != 0:
            return f"whether {source}'s commits touch aw's fleet home ({home.root}) could not be checked: {out}"
        if out:
            return f"a commit of {source} to be sent ({out[:12]}) touches aw's fleet home ({home.root})"
        return ""

    async def git_here(self, argv: Sequence[str], given: str) -> tuple[int, str]:
        """argv, a git command of this computer's, a child of the run in its own group, given on its stdin: its exit
        status and its output, or its last words where it failed."""
        import asyncio

        from ..runs import children

        environ = {**self.opening.host.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
        pipe, job, group = asyncio.subprocess.PIPE, self.opening.ctx.job, children.GROUP
        try:
            process = await children.start(job, list(argv), group, environ, pipe, pipe, pipe, children.PROGRAM)
        except OSError as error:
            return 127, f"git: {error.strerror or error}"
        try:
            out, err = await asyncio.wait_for(process.communicate(given.encode()), handoff.QUICK.seconds)
        except TimeoutError:
            runner._kill(process)
            await process.wait()
            return -1, f"it took longer than {handoff.QUICK.seconds:g} s"
        except BaseException:
            runner._kill(process)
            raise
        status = int(process.returncode or 0)
        said = plain_text((err if status else out).decode(errors="replace")).strip()
        return status, one_line(said, 200) if status else said

    async def send(self, refs: Sequence[str]) -> tuple[int, str]:
        """git send-pack of refs (send_command), a child of the run in its own group as handoff's rsync is (C27):
        its exit status and what it said, plain; a folder that is no plain path is git's refusal, 128."""
        import asyncio

        from ..runs import children

        opening = self.opening
        try:
            argv, env = send_command(str(self.plan["source"]), opening.reached, self.folder, opening.host.environ)
        except ValueError as error:
            return 128, f"fatal: {error}"
        pipe, job = asyncio.subprocess.PIPE, opening.ctx.job
        try:
            process = await children.start(job, argv, children.GROUP, env, pipe, pipe, pipe, children.PROGRAM)
        except OSError as error:
            return 127, f"git: {error.strerror or error}"
        try:
            _, err = await asyncio.wait_for(process.communicate("\n".join(refs).encode()), handoff.SENDING)
        except TimeoutError:
            runner._kill(process)
            await process.wait()
            return -1, f"it took longer than {handoff.SENDING:g} s"
        except BaseException:
            runner._kill(process)
            raise
        return int(process.returncode or 0), plain_text(err.decode(errors="replace")).strip()
