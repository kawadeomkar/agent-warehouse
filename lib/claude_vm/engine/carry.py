"""`code`'s carry beside the sessions (card G18a; §16.4): the rest of this computer's Claude Code - auto memory,
instructions, settings, plugins, prompt history and extensions - each part behind its switch. The decisions are
claude_config.py's; the reads and the writer are today's claude_config_info and claude_config_carry, run by the helper
(guest/bundle.py's MODULES) here and on the VM through the handoff's two functions of that kind.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, cast

from .. import claude_config, sessions
from ..ssh import runner
from ..text import plain_text
from . import handoff

SUBDIR = "claude-config"
SWITCHES = {
    "memory": "claude_memory_sync",
    "instructions": "claude_instructions_sync",
    "settings": "claude_settings_sync",
    "plugins": "claude_plugins_sync",
    "history": "claude_history_sync",
    "extensions": "claude_extensions_sync",
}
MANAGED = ("autoUpdatesChannel", "env")
TIMEOUT = ("/usr/bin/timeout", "-k", "30", "300")
INSTALLING = runner.Limits(seconds=360.0, silent=None)
MEMORY = re.compile(r"projects/")
MEMORY_FOLDER = re.compile(r"projects/[^/]+/memory/")
INSTRUCTIONS = re.compile(r"(CLAUDE\.md\Z|rules/)")
EXTENSIONS = re.compile(r"((skills|agents|commands|output-styles|workflows|themes)/|keybindings\.json\Z)")

CONFIG_DIR = """set -u
d=$1
if [ -L "$d" ] || { [ -e "$d" ] && [ ! -d "$d" ]; } || [ -L "$d/mirror" ]; then echo refused; exit 0; fi
if [ -e "$d" ]; then found=there; else found=absent; fi
if [ "$2" = make ]; then mkdir -p -- "$d"; chmod 0700 -- "$d"; fi
echo "ok $found"
"""
COMMANDS: dict[str, tuple[str, ...] | str] = {"config-dir": CONFIG_DIR, "plugin": TIMEOUT}


def refused(settings: Mapping[str, object]) -> str:
    """The sentence that refuses claude_settings_sync_keys where it names a setting code never carries, "" otherwise
    or with claude_settings_sync off."""
    if settings.get("claude_settings_sync") is False:
        return ""
    names = claude_config.claude_settings_refused(_keys(settings))
    if not names:
        return ""
    return (
        f"claude_settings_sync_keys names {plain_text(', '.join(names))}, which code never carries to a VM: a"
        " credential or what makes one, this machine's paths, what the claude_code step or the session copy owns,"
        " plugins and MCP trust. Take it out; for a setting of your own on every VM, claude_code_settings sets it."
    )


def _keys(settings: Mapping[str, object]) -> list[str]:
    given = settings.get("claude_settings_sync_keys") or ()
    return [str(each) for each in given] if isinstance(given, (list, tuple)) else []


def managed(settings: Mapping[str, object]) -> list[str]:
    """The top-level settings the claude_code step writes, never carried: claude_code_settings' keys and MANAGED."""
    given = settings.get("claude_code_settings")
    return [*(str(key) for key in given), *MANAGED] if isinstance(given, Mapping) else list(MANAGED)


def shaped(answer: Mapping[str, Any]) -> bool:
    """Whether the writer's answer is one the sentences read: lists of names, a count and yes-or-nos."""
    settings = answer.get("settings", {})
    return (
        all(_names(answer.get(key, [])) for key in ("written", "left", "removed", "unreadable", "not_written"))
        and type(answer.get("history", 0)) is int
        and isinstance(answer.get("refused", False), bool)
        and isinstance(settings, Mapping)
        and all(_names(settings.get(key, [])) for key in ("written", "left", "removed"))
        and isinstance(settings.get("unreadable", False), bool)
    )


def _names(given: object) -> bool:
    return isinstance(given, list) and all(isinstance(each, str) for each in given)


def _count(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


class Carry:
    """One run's carry, for opening (engine/code.py's Opening): read after the handoff's reads, written after its
    copies, then said in the window's report."""

    def __init__(self, opening: Any) -> None:
        self.opening = opening
        values = opening.settings
        self.parts = {part: values.get(name) is not False for part, name in SWITCHES.items()}
        self.parts["history"] = self.parts["history"] and opening.handoff.on
        self.extra = _keys(values)
        self.managed = managed(values)
        self.owned = bool(values.get("claude_code_global_instructions"))
        self.here = handoff.here_dir(opening.host.environ)
        self.there = self.dir = ""
        self.found: dict[str, Any] = {}
        self.plan: dict[str, Any] = {}
        self.dir_ok = True
        self.dir_there = False
        self.sent: tuple[int, str] | None = None
        self.carried: dict[str, Any] = {}
        self.failure = ""
        self.unread = False
        self.plugins: dict[str, Any] = {"install": [], "marketplaces": [], "left": [], "unread": False}
        self.installed: list[str] = []
        self.not_installed: list[str] = []

    @property
    def on(self) -> bool:
        return any(self.parts.values())

    @property
    def vm_name(self) -> str:
        return str(self.opening.asked.name)

    @property
    def writes(self) -> bool:
        """Whether this run records anything on the VM: a file to send, a note, a setting or a prompt."""
        plan = self.plan
        return self.on and bool(
            claude_config.claude_config_rsync(plan)
            or plan.get("generated")
            or (plan.get("settings") or {}).get("values")
            or plan.get("history")
        )

    async def on_machine(self, name: str, words: Sequence[str], limits: runner.Limits = handoff.QUICK) -> runner.Result:
        """The command COMMANDS names, words after it, run on the VM as its account."""
        fixed = COMMANDS[name]
        command = ["sh", "-c", fixed, "sh", *words] if isinstance(fixed, str) else [*fixed, *words]
        opening = self.opening
        return await runner.run(opening.ctx.job, opening.reached, command, None, limits, dict(opening.host.environ))

    async def read(self, home: str, root: str, files_dir: str) -> None:
        """What goes where: this computer's Claude Code read, the checkouts at each end, the plan settled. Nothing
        written at either end."""
        moving, parts = self.opening.handoff, self.parts
        self.there = f"{home.rstrip('/')}/.claude"
        self.dir = f"{files_dir}/{SUBDIR}"
        planned = moving.plan.get("sessions") or []
        asked: dict[str, object] = {
            "path": self.here,
            "memory": parts["memory"],
            "instructions": parts["instructions"],
            "plugins": parts["plugins"],
            "extensions": parts["extensions"],
            "history": [each["id"] for each in planned] if parts["history"] else [],
            "repo_paths": True,
        }
        if parts["settings"]:
            asked["settings"] = claude_config.claude_settings_asked(self.extra)
        self.found = await moving.helper_here("claude_config_info", asked)
        there = moving.projects
        if not moving.on:
            there = (await moving.helper_there("git_checkouts_info", {"under": root}, handoff.READING)).get(
                "checkouts"
            ) or []
        here: list[dict[str, Any]] = []
        if parts["memory"]:
            more = sessions.claude_session_dirs(moving.listed) if moving.on else []
            paths = claude_config.claude_config_paths(self.found.get("repo_paths") or {}, there, more)
            if paths:
                here = (await moving.helper_here("git_checkouts_info", {"paths": paths})).get("checkouts") or []
        options = {
            "memory": parts["memory"],
            "instructions": parts["instructions"],
            "instructions_owned": self.owned,
            "settings": parts["settings"],
            "managed": self.managed,
            "extra": self.extra,
            "history": parts["history"],
            "extensions": parts["extensions"],
            "history_projects": {each["id"]: each["checkout"] for each in planned},
        }
        self.plan = claude_config.claude_config_plan(self.found, here, there, self.here, self.there, options)

    async def write(self) -> None:
        """The files sent into the mirror, the writer run on the VM, then the plugins installed by the VM's own
        claude. What fails is said, never the run's end."""
        if not self.on:
            return
        look = await self.on_machine("config-dir", [self.dir, "make" if self.writes else "look"])
        lines = look.lines if isinstance(look, runner.Done) and look.status == 0 else ()
        if lines[-1:] not in (("refused",), ("ok there",), ("ok absent",)):
            raise handoff.Stopped(
                f"{self.dir} on {self.vm_name} could not be looked at: {self.opening.handoff._why(look)}.",
                refused=False,
            )
        self.dir_ok = lines[-1] != "refused"
        self.dir_there = lines[-1] == "ok there"
        files = claude_config.claude_config_rsync(self.plan)
        if files and self.dir_ok:
            self.sent = await self.opening.handoff.rsync(files, self.here, f"{self.dir}/mirror")
        await self._carry()
        if self.parts["plugins"] and (self.found.get("plugins") or {}).get("enabled"):
            await self._plugins()

    async def _carry(self) -> None:
        plan, moving = self.plan, self.opening.handoff
        copied = {*moving.copied.get("written", []), *moving.copied.get("unchanged", [])}
        asked: dict[str, object] = {
            "dest": self.there,
            "mirror": f"{self.dir}/mirror",
            "manifest": f"{self.dir}/manifest.json",
            "scopes": plan.get("scopes") or [],
            "files": plan.get("files") or [],
            "generated": plan.get("generated") or [],
            "appended": plan.get("appended") or {},
            "held": plan.get("held") or [],
            "history": [line for line in plan.get("history") or [] if line.get("sessionId") in copied],
        }
        if self.parts["settings"]:
            settings = plan.get("settings") or {}
            asked["settings"] = {
                "values": settings.get("values") or {},
                "items": settings.get("items") or [],
                "managed": settings.get("managed") or [],
                "unreadable": bool(settings.get("unreadable")),
            }
        try:
            answer = await moving.helper_there("claude_config_carry", asked, handoff.READING)
        except handoff.Stopped as stopped:
            self.failure = stopped.sentence
            return
        self.unread = not shaped(answer)
        self.carried = {} if self.unread else answer

    async def _plugins(self) -> None:
        candidates = handoff.candidates(self.there)
        asked = {"path": self.there, "plugins_there": True, "claude": candidates}
        there: dict[str, Any]
        try:
            there = (await self.opening.handoff.helper_there("claude_config_info", asked, handoff.READING)).get(
                "plugins"
            ) or {}
        except handoff.Stopped:
            there = {}
        claude = str(there.get("claude") or "")
        if claude not in candidates:
            there = {}
        self.plugins = cast("dict[str, Any]", claude_config.claude_plugins_plan(self.found.get("plugins"), there))
        for repository in self.plugins["marketplaces"]:
            await self.on_machine("plugin", [claude, "plugin", "marketplace", "add", repository], INSTALLING)
        for plugin in self.plugins["install"]:
            done = await self.on_machine("plugin", [claude, "plugin", "install", plugin, "--scope", "user"], INSTALLING)
            ok = isinstance(done, runner.Done) and done.status == 0
            (self.installed if ok else self.not_installed).append(plugin)

    def said(self) -> str:
        """What the window's report says of the carry, a part at a time: "" with every part off."""
        if not self.on or not self.plan:
            return ""
        parts = (self._memory(), self._instructions(), self._settings(), self._plugins_said(), self._extensions(),
                 self._history())  # fmt: skip
        return (" ".join(each for each in parts if each) + self._failed()).strip()

    def _result(self, key: str, pattern: re.Pattern[str]) -> list[str]:
        return [str(path) for path in self.carried.get(key) or [] if pattern.match(str(path))]

    def _memory(self) -> str:
        if not self.parts["memory"]:
            return ""
        vm, memory = self.vm_name, self.plan.get("memory") or {}
        folders = memory.get("folders") or []
        written, removed = self._result("written", MEMORY), self._result("removed", MEMORY)
        left = [MEMORY_FOLDER.sub("", path, count=1) for path in self._result("left", MEMORY)]
        text = ""
        if folders:
            gone = f", {len(removed)} removed, gone here" if removed else ""
            text = (
                f"The auto memory of {', '.join(each['repository'] for each in folders)} is in"
                f" {'its folder' if len(folders) == 1 else 'their folders'} on {vm}"
                f" ({_count(len(written), 'file', 'files')} written now{gone})."
            )
        if left:
            text += f" Left as {vm} changed them: {', '.join(left)}."
        if memory.get("ambiguous"):
            names = ", ".join(each["repository"] for each in memory["ambiguous"])
            text += f" Not copied, notes of one repository in more than one folder here: {names}."
        if self.found.get("memory_over"):
            text += f" Not copied, a memory folder past code's bound: {', '.join(self.found['memory_over'])}."
        if memory.get("shared"):
            names = ", ".join(each["repository"] for each in memory["shared"])
            text += (
                " Not copied, a memory folder here whose path Claude Code names as it names another checkout's too, so"
                f" whose notes they are is unclear: {names}."
            )
        if folders:
            text += " claude_memory_sync: false keeps it here."
        return plain_text(text.strip())

    def _instructions(self) -> str:
        if not self.parts["instructions"]:
            return ""
        vm, plan = self.vm_name, self.plan.get("instructions") or {}
        files = plan.get("files") or []
        written, left = self._result("written", INSTRUCTIONS), self._result("left", INSTRUCTIONS)
        text = ""
        if files:
            text = f"Your global instructions ({', '.join(files)}) are on {vm} ({len(written)} written now)."
        if left:
            text += f" Left as {vm} changed them: {', '.join(left)}."
        if plan.get("owned"):
            text += f" ~/.claude/CLAUDE.md is claude_code_global_instructions' on {vm}, so this machine's stays here."
        if plan.get("over"):
            text += " rules/ stayed here: past the 1000 files or 16 MB one copy takes."
        if plan.get("imports"):
            text += f" What CLAUDE.md imports stays here: {', '.join(plan['imports'])}."
        if files:
            text += " claude_instructions_sync: false keeps them here."
        return plain_text(text.strip())

    def _settings(self) -> str:
        if not self.parts["settings"]:
            return ""
        vm, plan = self.vm_name, self.plan.get("settings") or {}
        result = self.carried.get("settings") or {}
        left = plan.get("left") or {}
        if not (plan.get("values") or result.get("removed") or any(left.values()) or plan.get("unreadable")):
            return ""
        if plan.get("unreadable"):
            return "This machine's settings.json is no JSON object code can read, so none of it was carried."
        written = result.get("written") or []
        text = f"Settings: {len(plan.get('values') or {})} on {vm}"
        text += f" ({', '.join(written)} written now)." if written else "."
        if result.get("left"):
            text += f" Left as {vm} changed them: {', '.join(result['left'])}."
        if result.get("removed"):
            text += f" Removed there, no longer carried from here: {', '.join(result['removed'])}."
        if result.get("unreadable"):
            text += f" settings.json on {vm} is no JSON object code can read, so none was set there."
        why = (
            ("program", " (they run a program; claude_settings_sync_keys carries them)"),
            ("never", " (never carried)"),
            ("role", " (claude_code_settings' own)"),
            ("other", " (not known to code; claude_settings_sync_keys carries them)"),
        )
        kept = [", ".join(left[kind]) + reason for kind, reason in why if left.get(kind)]
        if kept:
            text += f" Left here: {'; '.join(kept)}."
        return plain_text(text + " claude_settings_sync: false keeps them here.")

    def _plugins_said(self) -> str:
        if not self.parts["plugins"]:
            return ""
        vm, plan = self.vm_name, self.plugins
        text = ""
        if plan.get("unread"):
            text = f"Plugins: {vm}'s Claude Code could not list its own, so none of this machine's was installed there."
        if self.installed:
            text += f"Plugins installed on {vm}: {', '.join(self.installed)}."
        if self.not_installed:
            lines = "; ".join(f"claude plugin install {each} --scope user" for each in self.not_installed)
            text += (
                f" Not installed, a command of its own to accept, or its install failed: to install by hand on {vm},"
                f" {lines}."
            )
        if plan.get("left"):
            text += f" Not installed, their marketplace not on GitHub but on this machine: {', '.join(plan['left'])}."
        if self.installed or self.not_installed:
            text += " claude_plugins_sync: false keeps them here."
        return plain_text(text.strip())

    def _extensions(self) -> str:
        if not self.parts["extensions"]:
            return ""
        vm, plan = self.vm_name, self.plan.get("extensions") or {}
        files = plan.get("files") or []
        written, left = self._result("written", EXTENSIONS), self._result("left", EXTENSIONS)
        text = ""
        if files:
            text = (
                f"Your skills, agents and commands: {_count(len(files), 'file', 'files')} on {vm}"
                f" ({len(written)} written now)."
            )
        if left:
            text += f" Left as {vm} changed them: {', '.join(left)}."
        if plan.get("over"):
            text += " Your skills, agents and commands stayed here: past the 2000 files or 64 MB one copy takes."
        if files:
            text += " claude_extensions_sync: false keeps them here."
        return plain_text(text.strip())

    def _history(self) -> str:
        if not self.parts["history"]:
            return ""
        count = int(self.carried.get("history") or 0)
        text = (
            f"{count} of their prompts added to {self.vm_name}'s history, for the up arrow there (claude_history_sync:"
            " false keeps them here)."
            if count > 0
            else ""
        )
        if self.found.get("history_over"):
            text += " Prompts past the 8 MB one copy takes stayed here."
        return text.strip()

    def _failed(self) -> str:
        vm, result, plan = self.vm_name, self.carried, self.plan
        text = ""
        if self.failure:
            text += f" {vm}'s ~/.claude could not take what code carries there: {self.failure.rstrip('.')}."
        if self.unread:
            text += f" What the writer on {vm} answered is no answer code reads, so what it carried there is not said."
        if result.get("not_written"):
            text += f" Not written there, its write failed: {', '.join(result['not_written'])}."
        if result.get("unreadable"):
            status = f" (it exited {self.sent[0]})" if self.sent is not None and self.sent[0] != 0 else ""
            text += (
                f" rsync could not send {len(result['unreadable'])} of the files to {vm}{status}, so they are there as"
                " an earlier run left them, or not at all."
            )
        if result.get("refused") or not self.dir_ok:
            text += (
                f" Nothing was carried: {self.dir} on {vm}, or its mirror, is a link or no folder. Move it away, and"
                " the next code carries it."
            )
        if plan.get("missing") and self.dir_there:
            text += (
                f" Nothing of this machine's Claude Code was carried: {self.here} is not there, so what an earlier run"
                f" carried stays on {vm} as it is."
            )
        if plan.get("unread"):
            text += (
                f" Not read here, so not carried, and left as they are on {vm} (a link, or one this machine may not"
                f" read): {', '.join(plan['unread'])}."
            )
        return plain_text(text)
