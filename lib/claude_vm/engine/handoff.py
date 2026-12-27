"""`code`'s session handoff (card G18; §16.4): this computer's recent Claude Code sessions copied to the VM, and
--session's resumed there. The decisions are sessions.py's; the reads and the copy are the helper's modules
(guest/helper/, guest/bundle.py's MODULES), here by this computer's Python and there by the VM's.
"""

from __future__ import annotations

import json
import posixpath
import re
import shlex
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from .. import sessions
from ..guest import bundle, remote
from ..guest.layer2 import remote_control
from ..schema.printer import said
from ..schema.words import Line
from ..ssh import runner
from ..text import one_line, plain_text

DAYS = 30
SUBDIR = "claude-sessions"
PYTHON = bundle.PYTHON
INSTALLED = ("/usr/local/bin/claude", "/usr/bin/claude")
SIZE = "256M"
NO_BOUND = ("", "0", "false", "none")
FOLDER_NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")
EXCEPTION = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
MODULE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}(?:\.[A-Za-z_][A-Za-z0-9_]{0,99}){0,9}")
LINES = 1_000_000
PARTIAL = (23, 24)
READING = runner.Limits(seconds=600.0, silent=None)
QUICK = runner.Limits(seconds=30.0, silent=None)
FETCHING = runner.Limits(seconds=300.0, silent=None)
SENDING = 3600.0
SIZES = (("Y", 1 << 80), ("Z", 1 << 70), ("E", 1 << 60), ("P", 1 << 50), ("T", 1 << 40), ("G", 1 << 30),
         ("M", 1 << 20), ("K", 1 << 10), ("B", 1))  # fmt: skip

SESSION_DIR = """set -u
d=$1
if [ -L "$d" ] || { [ -e "$d" ] && [ ! -d "$d" ]; } || [ -L "$d/mirror" ]; then echo refused; exit 0; fi
if [ "$2" = make ]; then mkdir -p -- "$d"; chmod 0700 -- "$d"; fi
echo ok
"""
GIT = ("git", "--no-optional-locks", "-C")
COMMANDS: dict[str, tuple[str, ...] | str] = {
    "session-dir": SESSION_DIR,
    "remote-control": ("systemctl", "is-active", "--quiet"),
    "fetch": ("env", "GIT_TERMINAL_PROMPT=0", *GIT),
    "behind": GIT,
    "switch": GIT,
    "merge": GIT,
    "create": GIT,
    "track": GIT,
    "head": GIT,
}
SUBCOMMANDS = {
    "fetch": ("fetch", "--quiet", "origin"),
    "behind": ("merge-base", "--is-ancestor"),
    "switch": ("switch", "--quiet"),
    "merge": ("merge", "--ff-only", "--quiet"),
    "create": ("switch", "--quiet", "--create"),
    "track": ("branch", "--quiet"),
    "head": ("rev-parse", "HEAD"),
}


class Stopped(Exception):
    """The handoff stopped code: the sentence; refused where nothing was written (exit 1), else failed (exit 2)."""

    def __init__(self, sentence: str, *, refused: bool = True) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.refused = refused


def human(size: int) -> str:
    """size in bytes as Ansible's human_readable says it: 256.00 MB, 12.00 Bytes."""
    suffix, limit = next((each for each in SIZES if size >= each[1]), SIZES[-1])
    return f"{size / limit:.2f} {suffix + 'B' if limit != 1 else 'Bytes'}"


def here_dir(environ: Mapping[str, str]) -> str:
    """This computer's Claude Code directory: CLAUDE_CONFIG_DIR, else HOME's .claude."""
    return str(environ.get("CLAUDE_CONFIG_DIR") or "") or f"{str(environ.get('HOME', '')).rstrip('/')}/.claude"


def candidates(there: str) -> list[str]:
    """Where the VM's Claude Code is looked for, as the installers put it, never on PATH."""
    return [f"{posixpath.dirname(there)}/.local/bin/claude", *INSTALLED]


def _document(lines: Sequence[object]) -> dict[str, Any] | None:
    return lines[0] if len(lines) == 1 and isinstance(lines[0], dict) else None


def _raised_at(document: Mapping[str, Any]) -> str:
    """Where a helper's document says its exception was raised, " at line <n> of <module>", or "" where it says no
    such place."""
    module, line = document.get("module"), document.get("line")
    if isinstance(module, str) and MODULE.fullmatch(module) and isinstance(line, int) and not isinstance(line, bool):
        return f" at line {line} of {module}" if 0 < line < LINES else ""
    return ""


class Handoff:
    """One run's handoff, for opening (engine/code.py's Opening): read before the folder is settled, written after
    code's directory, then said in the window's report."""

    def __init__(self, opening: Any, session: str) -> None:
        self.opening = opening
        self.session = session
        values = opening.settings
        self.sync = values.get("claude_sessions_sync") is not False
        self.subagents = values.get("claude_sessions_sync_subagents") is not False
        self.size = values.get("claude_sessions_sync_max_size", SIZE)
        self.on = self.sync or bool(session)
        self.here = here_dir(opening.host.environ)
        self.there = ""
        self.dir = ""
        self.plan: dict[str, Any] = {}
        self.listed: list[dict[str, Any]] = []
        self.projects: list[dict[str, Any]] = []
        self.vm: dict[str, Any] = {}
        self.git_there: dict[str, Any] = {}
        self.commit = self.upstream = ""
        self.remote_control = False
        self.dir_ok = True
        self.sent: tuple[int, str] | None = None
        self.copied: dict[str, Any] = {}

    @property
    def vm_name(self) -> str:
        return str(self.opening.asked.name)

    def _line(self, verb: str, values: dict[str, object]) -> Line:
        return Line(verb, values, host_flag=self.opening.host.host_flag)

    def cap(self) -> int:
        """claude_sessions_sync_max_size in bytes, 0 for no bound: Stopped for a value that is no size."""
        cap = sessions.claude_sessions_cap(self.size)
        if str(self.size if self.size is not None else "").strip().lower() not in NO_BOUND and cap <= 0:
            raise Stopped(
                "claude_sessions_sync_max_size is the most one copy of this machine's Claude Code sessions sends, a"
                f" size such as 256M or 1G, or 0 for no bound, not {plain_text(str(self.size))}."
            )
        return cap

    def before(self, terminal: bool, editor_tasks: bool) -> int:
        """What is refused before anything is read: --session without the window's Claude terminal, and a bound that
        is no size. The bound in bytes."""
        if self.session and not (terminal or not editor_tasks):
            raise Stopped(
                "--session opens the session in the window's Claude terminal, which editor_claude_terminal: false turns"
                f" off. Without it, run `claude --resume {self.session}` in the project's folder on {self.vm_name}."
            )
        return self.cap() if self.sync else 0

    async def helper_here(self, verb: str, asked: Mapping[str, object]) -> dict[str, Any]:
        """verb, a module of bundle.MODULES, run by the helper on this computer's Python: its document."""
        import asyncio

        from ..runs import children

        job, env = self.opening.ctx.job, dict(self.opening.host.environ)
        pipe = asyncio.subprocess.PIPE
        try:
            script = bundle.script([verb], dict(asked)).encode()  # noqa: TID251
            command = bundle.command(sys.executable)  # noqa: TID251
            process = await children.start(job, command, children.GROUP, env, pipe, pipe, pipe, children.PROGRAM)
        except (OSError, ValueError) as error:
            raise Stopped(f"This computer's Claude Code could not be read: {error}.", refused=False) from None
        try:
            out, _ = await asyncio.wait_for(process.communicate(script), READING.seconds)
        except TimeoutError:
            runner._kill(process)
            await process.wait()
            raise Stopped(f"{verb} took longer than {READING.seconds:g} s on this computer.", refused=False) from None
        except BaseException:
            runner._kill(process)
            raise
        lines = out.decode(errors="replace").splitlines()
        document = None
        if lines[:1] == [bundle.STARTED] and len(lines) == 2:
            try:
                document = json.loads(lines[1])
            except ValueError:
                document = None
        if not isinstance(document, dict):
            raise Stopped(f"{verb} failed on this computer (exit {process.returncode}).", refused=False)
        return self._failed(verb, document, "this computer")

    async def helper_there(
        self, verb: str, asked: Mapping[str, object], limits: runner.Limits, written: str = ""
    ) -> dict[str, Any]:
        """verb run by the helper on the VM as its account: its document. written, what the run wrote before it, makes
        the verb's failure a failure, never a refusal."""
        answer = await remote.helper(
            self.opening.ctx.job,
            self.opening.reached,
            verb,
            asked=dict(asked),
            as_root=False,
            limits=limits,
            env=dict(self.opening.host.environ),
            python=PYTHON,
        )
        if isinstance(answer, remote.Answer):
            document = _document(answer.lines)
            if document is None:
                raise Stopped(f"{verb} failed on {self.vm_name} (exit {answer.status}).", refused=False)
            return self._failed(verb, document, self.vm_name, written)
        why = getattr(answer, "said", "") or getattr(answer, "why", "") or "it answered nothing whole"
        raise Stopped(f"{verb} could not run on {self.vm_name}: {one_line(why, 300)}.", refused=False)

    @staticmethod
    def _failed(verb: str, document: dict[str, Any], where: str, written: str = "") -> dict[str, Any]:
        if not document.get("failed"):
            return document
        error = str(document.get("error") or "")
        if error:
            raised = error if EXCEPTION.fullmatch(error) else "an exception"
            sentence = f"{verb} failed on {where}, raising {raised}{_raised_at(document)}"
        else:
            sentence = f"{plain_text(str(document.get('msg') or verb + ' failed')).rstrip('.')} (on {where})"
        if written:
            raise Stopped(f"{sentence}, after {written}.", refused=False)
        raise Stopped(f"{sentence}.", refused=not error)

    async def on_machine(self, name: str, words: Sequence[str], limits: runner.Limits = QUICK) -> runner.Result:
        """The command COMMANDS names, its SUBCOMMANDS' words and words after it, run on the VM as its account."""
        fixed = COMMANDS[name]
        if isinstance(fixed, str):
            command = ["sh", "-c", fixed, "sh", *words]
        elif fixed[-1] == "-C":
            command = [*fixed, words[0], *SUBCOMMANDS[name], *words[1:]]
        else:
            command = [*fixed, *words]
        opening = self.opening
        return await runner.run(opening.ctx.job, opening.reached, command, None, limits, dict(opening.host.environ))

    def _why(self, result: runner.Result) -> str:
        if isinstance(result, runner.Done):
            return one_line(result.said, 300) or f"it ended with exit {result.status}"
        return one_line(getattr(result, "said", "") or getattr(result, "why", "") or "it did not answer", 300)

    async def read(self, home: str, root: str, files_dir: str, project: str, cap: int) -> str:
        """Which sessions go to which checkout, and with --session whether it can be opened: nothing written at either
        end. The folder --session opens ("" without it)."""
        self.there = f"{home.rstrip('/')}/.claude"
        self.dir = f"{files_dir}/{SUBDIR}"
        ids = [self.session] if self.session else []
        found = await self.helper_here(
            "claude_sessions_info",
            {"path": self.here, "days": DAYS if self.sync else 0, "ids": ids, "repo_paths": True},
        )
        listed = self.listed = found.get("sessions") or []
        dirs = await self.helper_here("git_checkouts_info", {"paths": sessions.claude_session_dirs(listed)})
        projects = await self.helper_there("git_checkouts_info", {"under": root}, READING)
        self.projects = projects.get("checkouts") or []
        self.vm = await self.helper_there(
            "claude_sessions_info",
            {"path": self.there, "mirror": f"{self.dir}/mirror", "claude": candidates(self.there)},
            READING,
        )
        self.plan = sessions.claude_sessions_plan(
            listed,
            dirs.get("checkouts") or [],
            self.projects,
            self.vm.get("version") or "",
            found.get("repo_paths") or {},
            self.there,
            self.session,
            project,
            self.vm_name,
            list(self.vm.get("registered") or {}),
            cap,
            self.subagents,
            self.vm.get("mirrored") or {},
        )
        if not self.session:
            return ""
        return await self._openable(root, files_dir)

    async def _openable(self, root: str, files_dir: str) -> str:
        entry = self.plan["session"]
        if entry.get("problem"):
            raise Stopped(plain_text(entry["problem"]))
        vm, branch = self.vm_name, str(entry.get("branch") or "")
        here = (await self.helper_here("git_checkouts_info", {"paths": [entry["dir"]], "status": True,
                                                              "branch": branch}))["checkouts"][0]  # fmt: skip
        top = here.get("toplevel", "")
        sync = self.opening.repository
        await sync.match(str(entry["checkout"]), root, files_dir)
        carried = sync.carries(str(top), branch)
        if not here.get("clean") and not carried:
            raise Stopped(
                f"{top} has changes that are not committed, which {vm} would not see. Commit them (or stash them),"
                " push, and run this again."
            )
        if not here.get("branch_head"):
            raise Stopped(f"The branch session {self.session} last ran on, {branch}, is not in {top} any more.")
        if not carried:
            _pushed(here, branch, top, vm)
        self.commit, self.upstream = str(here["branch_head"]), str(here.get("upstream_branch") or "")
        asked = {"paths": [entry["checkout"]], "status": True, "branch": branch, "busy": True}
        self.git_there = (await self.helper_there("git_checkouts_info", asked, READING))["checkouts"][0]
        unit = remote_control.unit(self.opening.settings)
        result = await self.on_machine("remote-control", [unit])
        self.remote_control = isinstance(result, runner.Done) and result.status == 0
        there = self.git_there
        opened = (self.vm.get("registered") or {}).get(self.session) or 0
        path = plain_text(str(there.get("path", "")))
        if opened:
            raise Stopped(
                f"Session {self.session} is open on {vm} (claude, pid {opened}). Exit it there first: a session"
                " continues in one place at a time."
            )
        if not there.get("clean") and not carried:
            raise Stopped(
                f"{path} on {vm} has changes of its own. Commit, push or discard them there, then run this again: code"
                " moves a checkout only when nothing in it would be lost."
            )
        if not there.get("head_kept") and not carried:
            raise Stopped(
                f"{path} on {vm} is on a detached HEAD at {str(there.get('head', ''))[:12]}, which no branch,"
                " remote-tracking branch or tag holds, so moving it would lose that commit. Make a branch of it there"
                " (git switch --create <name>), then run this again."
            )
        if there.get("busy"):
            pids = ", ".join(str(pid) for pid in there["busy"])
            raise Stopped(
                f"claude is running in {path} on {vm} (pid {pids}). Exit it first: code moves a checkout only when"
                " nobody is working in it."
            )
        name = str(entry.get("name") or "")
        if not FOLDER_NAME.fullmatch(name) or name in (".", ".."):
            raise Stopped(
                f"--session's checkout on {vm} is in a folder whose name a GitHub repository could not have, so code"
                f" does not hand it to an editor. Rename the folder there, or run claude --resume {self.session} in it"
                " yourself."
            )
        return name

    async def write(self, ctx_say: Any) -> None:
        """The copies written - the mirror rsync brings, then the copies Claude Code resumes - and with --session the
        VM's checkout brought to the session's commit by fast-forward only. ctx_say(text) says what is sent."""
        if not self.on:
            return
        planned = self.plan.get("sessions") or []
        look = await self.on_machine("session-dir", [self.dir, "make" if planned else "look"])
        if not (isinstance(look, runner.Done) and look.status == 0 and look.lines[-1:] in (("ok",), ("refused",))):
            raise Stopped(f"{self.dir} on {self.vm_name} could not be looked at: {self._why(look)}.", refused=False)
        self.dir_ok = look.lines[-1] == "ok"
        if planned and self.dir_ok:
            if self.sync:
                ctx_say(
                    f"Copying {len(planned)} of this machine's Claude Code sessions to {self.vm_name},"
                    f" {human(int(self.plan.get('bytes') or 0))} of them not there yet: claude_sessions_sync: false"
                    " copies none, claude_sessions_sync_max_size bounds it."
                )
            self.sent = await self.rsync(self.plan.get("files") or [])
            if self.sent[0] not in (0, *PARTIAL) and self.session:
                raise Stopped(f"rsync could not send the sessions to {self.vm_name}: {self.sent[1]}.", refused=False)
        asked = {
            "mirror": f"{self.dir}/mirror",
            "dest": self.there,
            "manifest": f"{self.dir}/manifest.json",
            "here": self.here,
            "sessions": planned,
            "keep": self.plan.get("mirror") or [],
            "subagents": self.subagents,
        }
        sent = f"rsync sent their files into {self.dir}/mirror, and " if self.sent is not None else ""
        written = f"{sent}what the copy wrote before it stopped stays in {self.there}/projects"
        self.copied = await self.helper_there("claude_sessions_copy", asked, READING, written)
        if self.session:
            self._copied_or_refused()
            if not self.opening.repository.session_carried:
                await self.forward()

    async def rsync(
        self, files: Sequence[str], source: str = "", mirror: str = "", lines: bool = False
    ) -> tuple[int, str]:
        """files, under source (this computer's projects folder), sent into mirror (the sessions' on the VM) over the
        run's own ssh line: rsync's exit status and what it said, in one line, or with lines line by line."""
        import asyncio

        from ..runs import children

        target: runner.Target = self.opening.reached
        shell = shlex.join([target.ssh, *runner.options(target), "-l", target.account, "-p", str(target.port), "--"])
        source, mirror = source or f"{self.here}/projects", mirror or f"{self.dir}/mirror"
        argv = ["rsync", "-az", "-r", "--files-from=-", "--itemize-changes", "-e", shell, f"{source}/",
                f"{target.address}:{mirror}/"]  # fmt: skip
        pipe, job = asyncio.subprocess.PIPE, self.opening.ctx.job
        try:
            process = await children.start(
                job, argv, children.GROUP, dict(self.opening.host.environ), pipe, pipe, pipe, children.PROGRAM
            )
        except OSError as error:
            return 127, f"rsync: {error.strerror or error}"
        try:
            _, err = await asyncio.wait_for(process.communicate("\n".join(files).encode()), SENDING)
        except TimeoutError:
            runner._kill(process)
            await process.wait()
            return -1, f"it took longer than {SENDING:g} s"
        except BaseException:
            runner._kill(process)
            raise
        said = plain_text(err.decode(errors="replace"))
        return int(process.returncode or 0), said.strip() if lines else one_line(said, None)

    def _copied_or_refused(self) -> None:
        copied, vm, sid = self.copied, self.vm_name, self.session
        if sid in [*copied.get("written", []), *copied.get("unchanged", []), *copied.get("continued", [])]:
            return
        unread = [each for each in copied.get("unreadable") or [] if each.get("id") == sid]
        if copied.get("refused") or not self.dir_ok:
            raise Stopped(
                f"Session {sid} was not copied to {vm}: {self.dir} there, or its mirror, is a link or no folder. Move"
                " it away, then run this again.",
                refused=False,
            )
        if unread:
            raise Stopped(f"Session {sid} was not copied to {vm}: {unread[0].get('why')}.", refused=False)
        folder = (copied.get("held") or {}).get(sid) or self.plan["session"].get("folder", "")
        raise Stopped(
            f"Session {sid} was continued on {vm} and here since code last copied it, so its copy there was left as it"
            f" is. To continue the one here on {vm}, move that copy away first: {self.there}/projects/{folder}/{sid}"
            ".jsonl.",
            refused=False,
        )

    async def forward(self) -> None:
        """The VM's checkout brought to the session's commit: its branch fetched from origin, then switched to and
        fast-forwarded, or made at the commit and set to track origin's."""
        entry, vm = self.plan["session"], self.vm_name
        checkout, branch, commit = entry["checkout"], entry["branch"], self.commit
        spec = f"+refs/heads/{self.upstream}:refs/remotes/origin/{self.upstream}"
        fetched = await self.on_machine("fetch", [checkout, spec], FETCHING)
        if not (isinstance(fetched, runner.Done) and fetched.status == 0):
            login = self._line("login", {"names": [vm], "only": "github"})
            raise Stopped(
                said(
                    "{vm} could not fetch {upstream} from origin in {checkout}: {why} A private repository needs"
                    " GitHub's sign-in there: {login}.",
                    {"vm": vm, "upstream": self.upstream, "checkout": checkout, "why": self._why(fetched),
                     "login": login},
                ),
                refused=False,
            )  # fmt: skip
        written = f"session {self.session} was copied there and {checkout} fetched {self.upstream} from origin"
        found = await self.helper_there("git_checkouts_info", {"paths": [checkout], "target": commit}, READING, written)
        paths = [plain_text(str(each)) for each in found["checkouts"][0].get("overwrites") or []]
        if paths:
            more = f" and {len(paths) - 5} more" if len(paths) > 5 else ""
            raise Stopped(
                f"Moving {checkout} on {vm} to {commit[:12]} would overwrite what git does not track there, ignored"
                f" files among them: {', '.join(paths[:5])}{more}. Move them out of the way there, then run this"
                " again.",
                refused=False,
            )
        head = str(self.git_there.get("branch_head") or "")
        if head and head != commit:
            behind = await self.on_machine("behind", [checkout, head, commit])
            if not isinstance(behind, runner.Done) or behind.status not in (0, 1):
                raise Stopped(f"git could not compare {branch} on {vm} with {commit[:12]}: {self._why(behind)}.",
                              refused=False)  # fmt: skip
            if behind.status == 1:
                raise Stopped(
                    f"{branch} in {checkout} on {vm} has commits that are not on this machine's, so it was left as it"
                    " is. Push or drop them there, then run this again.",
                    refused=False,
                )
        steps: list[tuple[str, list[str]]] = []
        if head:
            if self.git_there.get("head_branch") != branch:
                steps.append(("switch", [checkout, branch]))
            if head != commit:
                steps.append(("merge", [checkout, commit]))
        else:
            steps += [("create", [checkout, branch, commit]),
                      ("track", [checkout, f"--set-upstream-to=origin/{self.upstream}", branch])]  # fmt: skip
        for name, words in steps:
            done = await self.on_machine(name, words)
            if not (isinstance(done, runner.Done) and done.status == 0):
                raise Stopped(f"git {SUBCOMMANDS[name][0]} failed in {checkout} on {vm}: {self._why(done)}.",
                              refused=False)  # fmt: skip
        now = await self.on_machine("head", [checkout])
        at = now.lines[0].strip() if isinstance(now, runner.Done) and now.status == 0 and now.lines else ""
        if at != commit:
            raise Stopped(
                f"{checkout} on {vm} is at {plain_text(at) or 'no commit'}, not at {commit}, where {branch} is here.",
                refused=False,
            )

    @property
    def moved(self) -> bool:
        return bool(self.session) and str(self.git_there.get("head") or "") != self.commit

    def cautions(self, root: str, target: str) -> str:
        """What to know before claude continues --session's session there, "" without one."""
        if not self.session:
            return ""
        text = (
            " The first time claude opens there it asks whether you trust the folder, and its first answer reads the"
            " whole conversation again, uncached: its recorded prompt now names the VM's memory folder."
        )
        if self.remote_control:
            text += (
                f" Remote Control runs on {self.vm_name}: a session it started works from {root}, where code cannot"
                f" see it, so make sure none was editing {target}."
            )
        return text

    def inputs(self, root: str, target: str) -> dict[str, object]:
        """The editor's plan's inputs of --session."""
        if not self.session:
            return {}
        return {
            "session_id": self.session,
            "session_branch": str(self.plan["session"].get("branch") or ""),
            "session_commit": self.commit,
            "session_moved": self.moved,
            "session_cautions": self.cautions(root, target),
        }

    def said(self) -> str:
        """What the window's report says of the copies: "" with claude_sessions_sync off."""
        if not self.sync or not self.plan:
            return ""
        plan, copied, vm = self.plan, self.copied, self.vm_name
        if not plan.get("claude"):
            return f"Claude Code is not installed on {vm} yet, so no session of this machine was copied there."
        copies = [*copied.get("written", []), *copied.get("unchanged", []), *copied.get("continued", [])]
        version = plan.get("newer_version") or ""
        install = self._line("deploy", {"names": [vm], "only": "configure"})
        newer = (
            said(". To copy them, install {version} there: {line} --set claude_code_version={version}, then {code}"
                 " again.", {"version": plain_text(version), "line": install, "code": self._line("code", {"name": vm})})
            if version else "."
        )  # fmt: skip
        listed = sessions.claude_sessions_listed(
            [
                [f" Left as they are, continued on {vm} since they were copied: ", copied.get("continued") or [], "."],
                [" Left as they are, changed both there and here since they were copied: ",
                 copied.get("diverged") or [], "; a copy moved out of the way is copied again."],
                [f" Not copied, written by a Claude Code newer than {vm}'s {self.vm.get('version') or ''}: ",
                 plan.get("newer") or [], newer],
                [f" Not copied, of a repository {vm} has more than one checkout of: ",
                 [each["id"] for each in plan.get("ambiguous") or []], "."],
                [" Not copied, in more than one folder here, so claude --resume could not tell which: ",
                 plan.get("twice") or [], "."],
                [f" Left as they are, open in a claude on {vm}: ", plan.get("open") or [], "."],
                [" Not copied: ", [each.get("id") for each in copied.get("unreadable") or []],
                 ", " + "; ".join(dict.fromkeys(str(each.get("why")) for each in copied.get("unreadable") or []))
                 + "."],
            ]
        )  # fmt: skip
        over = plan.get("over") or []
        if copies:
            text = (
                f"{len(copies)} of this machine's Claude Code sessions of the last {DAYS} days, of"
                f" {', '.join(plan.get('repositories') or [])}, {'is' if len(copies) == 1 else 'are'} on {vm}"
                f" ({len(copied.get('written') or [])} copied now): in claude there, /resume and then Ctrl+A lists"
                " them."
            )
        elif listed or over:
            text = f"No Claude Code session of this machine was copied to {vm}."
        else:
            text = (
                f"No Claude Code session of this machine's from the last {DAYS} days is of a repository {vm} has"
                " checked out, so none was copied."
            )
        text += listed
        if over:
            text += (
                f" {len(over)} more {'session' if len(over) == 1 else 'sessions'},"
                f" {human(int(plan.get('over_bytes') or 0))}, stayed here, past claude_sessions_sync_max_size"
                f" ({self.size})."
            )
        if self.sent is not None and self.sent[0] != 0:
            why = f": {self.sent[1]}" if self.sent[1] else ""
            text += (
                f" rsync could not send them all to {vm} (it exited {self.sent[0]}{why}), so a session it did not send"
                " is there as an earlier run left it, or not at all."
            )
        agents = copied.get("subagents") or {}
        if agents.get("written"):
            count = agents["written"]
            text += (
                f" With them, {count} subagent {'file' if count == 1 else 'files'} copied now"
                " (claude_sessions_sync_subagents: false keeps them here)."
            )
        if agents.get("left"):
            count = agents["left"]
            text += (
                f" {count} subagent {'file' if count == 1 else 'files'} left as {vm} changed them, a subagent continued"
                " there."
            )
        if copied.get("refused") or not self.dir_ok:
            text += (
                f" Nothing was copied: {self.dir} on {vm}, or its mirror, is a link or no folder. Move it away, and the"
                " next code copies them."
            )
        return text + " claude_sessions_sync: false turns the copying off."


def _pushed(here: Mapping[str, Any], branch: str, top: str, vm: str) -> None:
    """Stopped where branch in top, --session's checkout here, is not pushed to origin as it is here."""
    if not here.get("upstream_remote"):
        raise Stopped(f"{branch} in {top} has never been pushed: git push -u origin {branch}, then run this again.")
    if here.get("upstream_remote") != "origin":
        raise Stopped(
            f"{branch} in {top} tracks a branch of {here['upstream_remote']}, not of origin, which is what {vm}"
            " fetches from."
        )
    if here.get("upstream_head") != here.get("branch_head"):
        raise Stopped(
            f"{branch} in {top} is not where origin/{here.get('upstream_branch')} is here: push it (or pull), then"
            " run this again."
        )


def on(settings: Mapping[str, object], session: str) -> bool:
    """Whether code reads and copies sessions at all: claude_sessions_sync, or --session."""
    return settings.get("claude_sessions_sync") is not False or bool(session)
