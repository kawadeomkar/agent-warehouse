"""`code`: one VM, or one machine machines.yml lists (card J12), opened in the editor over its SSH alias (card G17;
docs/architecture/engine/4-engine.md §16.4).

The window step in plain code, over the pure decisions of editors/: the editor's plan
(editors/registry.py's `editor_open_plan`, each family's), the projects directory and `code`'s own directory on the VM
(sessions.py's `projects_dir` and `just_code_dir`), the alias's write (engine/aliases.py's `one`). The editors are
the list (`claude_editors`, cli/status_inputs.py's `EDITORS`, held to the inventory defaults by its test).

**Refused before anything is written**, here or on the VM, each in one sentence: an editor `code` cannot open (the
`editor` setting, or `--editor`); the managed SSH file switched off (`claude_ssh_config`); a VM the fleet does not own
(engine/fleet.py's `refusal`, read by a live read that changes nothing), or none of the name; a stopped VM, with the
line that starts it, and one that reports no address; a VM with no host key filed under its identity, with the line that
files it; a home on the VM (the password database's, read as its account) or a projects directory
(`vm_projects_dir`) that is not one plain absolute path; `code`'s own directory (`editor_files_dir`, else
`<projects>/.agent-warehouse`) that is not one, is `/`, is the projects directory, or is the folder opened with the
Claude terminal on; a folder that is not there, said with what the projects directory holds; and `code`'s own
directory that is a link or has one on the way below the projects directory, resolves outside it (`RESOLVED`), or is
inside a checkout (a `.git` in any folder from the first below the projects directory down to it), wherever
anything goes into it; and, with `claude_settings_sync` on, a `claude_settings_sync_keys` that names a setting code
never carries (engine/carry.py's `refused`), and with a repository sync to read, a `repo_sync_max_size` that is no
size (engine/repository.py's `refused`), before anything is read. The schema refuses more than one name and a
`--project` that is not one folder name before the handler runs (schema/rules.py's `code.2` and `check.project.2`).

**Then, in order**: the session handoff's reads (engine/handoff.py), which with `--session` settle the folder, and the
carry's beside them (engine/carry.py); the alias refreshed (`aliases.one`); what a repository sync would carry, read,
and why it carries nothing said (engine/repository.py); the editor found on this computer, by its
row's commands on PATH (each asked `--version` where the row says what it must answer, the first that does taken), and
for the family that reads them (`SETTINGS_FAMILY`) the extension it lacks installed through its own command line (the
one write here beyond the alias) and its settings read, never written, so that the plan says whether
`task.allowAutomaticTasks` will ask; for a plan that writes a task file, its first line read for the marker - and the
plan made, and refused where it refuses; GitHub's step of the window's Claude terminal, where the VM's gh holds no
login GitHub checked (read on its connection), a gh too old to say and the GitHub App's opt-in given a line alone and
nothing written or counted (§16.4), else: this run's own mark of its count (`helpers/github-counting-<ID>`, 0600, the
run's ID; its path and the go's looked at first, code's own directory made where new) written, then the fleet counted as
aw login counts it, which reads the pool again and every other running machine of it and lists the other hosts' pools
(guest/signin/github.py's `count`), then the go (`helpers/github-go`) written where it passed, or the plan made again
where it is held, and the mark removed, by its ID, on every way out; then the writes on the VM, as its account, every
one in `code`'s own directory:
that directory where anything goes into it (0755 where new, one that exists keeping its mode); the handoff's copies,
then the carry's; then the repository sync's directory, and beyond code's own directory `git send-pack` into the
checkout's own refs and `git_sync_apply`, the one writer in the checkout (engine/repository.py); the session
notes where they are on (`editor_session_notes`, with the Claude terminal or for an editor whose window runs no
task), those there read for their live section, kept as it is, the rest rendered from
vm_session.md.j2 by jinja2 alone with `aw` the program (`PRODUCT`, the product's name as text, as controller_writes.py's
list says it: files read on the VM later, never this run's lines) (`notes_text`), written as `session/<name>-session.md`
(0600, its directory 0700 where new); the plan's directories (as code's own), the helpers it names (files of
playbooks/files/, copied unchanged, 0644) and the plan's files, each written only where its bytes or its mode differ,
into a file beside it then renamed into place; then the window, the registry's command, started to outlive the run
(runs/children.py's `outlive`), and what the plan says of it reported. Nothing sets a trust, answers an editor's or
Claude Code's security question, or writes a setting of an editor's.

Every command run on the VM is one of `READS` or `WRITES`, by name, each a fixed script or program given its values as
arguments (tests/unit/test_aw_code.py holds it, from what the stand-in machine was sent), but GitHub's step's read of
the VM's own gh, the count's probe (guest/signin/github.py's `held`); every command run here is one of `HERE`'s,
the window's aside; the handoff's and the carry's are their own.

**Inside `deploy`** (`window(..., in_deploy=True)`, which card G10 composes into the chain) every failure of the window
is said with the `code` line that opens it later - for a VM found stopped, the deploy that starts it - and stops
nothing: the stage ends skipped.

Standard library, editors/ and the engine's modules at import; asyncio inside the coroutines; jinja2 inside
notes_text.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import posixpath
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import sessions
from ..cli.status_inputs import EDITORS
from ..editors import registry
from ..editors.common import HELPER_PATH, HELPERS
from ..editors.vscode import HELPERS as FAMILY_HELPERS
from ..editors.zed import TASKS
from ..fleet import hosts, overrides, paths, sealed
from ..guest import layer1
from ..guest.layer2 import remote_control
from ..hosts import model
from ..pve.answers import ProxmoxError
from ..runs.stages import DEPLOY, Declared, Stage
from ..schema import printer
from ..schema.printer import said
from ..schema.words import EXITS, Line
from ..ssh import hostkeys, runner
from ..status.lines import MINT, github_app_on, github_too_old_said
from ..text import one_line, plain_text
from ..vendors.transport import TransportError
from . import aliases, carry, claims, controller_writes, fleet, fleet_keys, handoff, report, repository, routes
from .configure import GITHUB_APP, home_of, kept_off, vm_settings

if TYPE_CHECKING:
    from ..runs.attached import Context

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
# The helpers' files, copied unchanged: playbooks/files/.
FILES = PROGRAM_ROOT / "playbooks" / "files"
NOTES_TEMPLATE = PROGRAM_ROOT / "lib" / "claude_vm" / "guest" / "helper" / "vm_session.md.j2"
PRODUCT = "aw"
# deploy's editor stage, and of its steps those built.
STAGE = "editor"
BUILT = (
    "find",
    "reach",
    "read-sessions",
    "folder",
    "alias",
    "read-repo",
    "editor-here",
    "directory",
    "copy-sessions",
    "carry-repo",
    "notes",
    "window",
)
_DEPLOYS = DEPLOY.stage(STAGE)
assert _DEPLOYS is not None
DECLARED = Declared(
    "code", (Stage(STAGE, _DEPLOYS.label, steps=tuple(step for step in _DEPLOYS.steps if step.key in BUILT)),)
)
# The NEXT STEPS matter of the window, and of a VM a deploy left stopped.
MATTER = "editor"
STOPPED_MATTER = "vm"
RUNS_UNREAD = "Not opening {name}: {why}; {again} tries it again."
# §16.4
PLAN_VMID = 100
UNFILED = (
    "Not opening {name}: no host key of {identity} is filed here, so its alias would refuse it: {deploy} adopts it and"
    " files its key."
)
# The helpers any editor's task runs, every one the plan may name: the shared one (code.yml's code_shared_helpers), then
# the family's that starts its terminal (its vars file's code_helpers, its module's HELPERS), held to both by the test.
SHARED_HELPERS = ("claude-start.sh",)
HELPER_NAMES = SHARED_HELPERS + tuple(FAMILY_HELPERS)
START_HELPER = SHARED_HELPERS[0]
# The family whose settings code reads and whose extension it installs; the extension, the one it is given.
SETTINGS_FAMILY = "vscode"
REMOTE_SSH = "ms-vscode-remote.remote-ssh"
# Where that editor keeps its settings, under the person's home, after $VSCODE_APPDATA and the person's configuration
# folder (paths.config_home), which it honours first (its vars file's code_vscode_settings_places).
SETTINGS_PLACES = (
    "Library/Application Support/Code/User/settings.json",
    ".config/Code/User/settings.json",
    "snap/code/current/.config/Code/User/settings.json",
    ".var/app/com.visualstudio.code/config/Code/User/settings.json",
)
# A path with a control character in it, which is never said or handed to the editor.
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# A time zone's name, as code.yml takes one from TZ, /etc/localtime's link or /etc/timezone.
ZONE = re.compile(r"[A-Za-z0-9_+-]{1,32}(?:/[A-Za-z0-9_+-]{1,32}){0,3}")
ZONE_PREFIX = re.compile(r"^:?(?:.*/zoneinfo/)?(?:posix/|right/)?")
# The bounds of a command on the VM, and of each of this computer's programs.
QUICK = runner.Limits(seconds=30.0, silent=None)
VERSION_SECONDS = 10.0
EXTENSIONS_SECONDS = 60.0
INSTALL_SECONDS = 300.0
# How long the window's command is watched for an exit that failed before the run goes on without it.
LAUNCH_GRACE = 2.0
# §16.4
GITHUB_PAST_TEN = (
    "Not signed in to GitHub. A sign-in here would be GitHub CLI sign-in {number} of the ten GitHub keeps, by this"
    " fleet's count, and GitHub documents that it revokes the oldest when an eleventh is made, so none is started here."
    " From your machine, {login} counts them again and asks first."
)
GITHUB_UNCOUNTED = (
    "Not signed in to GitHub. The fleet's GitHub CLI sign-ins could not be counted against the ten GitHub keeps"
    " ({why}), so none is started here. From your machine, {login} counts them and asks first."
)
# §16.10
GITHUB_MINT = (
    "Not signed in to GitHub. Under the GitHub App opt-in no GitHub sign-in starts here: the controller's mint signs gh"
    " in with the App's token, a mint now ({mint})"
)
GITHUB_OWN = (
    "GitHub left as it is: gh holds a login that is not the GitHub App's, which GitHub refused or did not answer for."
    " Under the GitHub App opt-in no GitHub sign-in starts here and no mint signs in over it: to sign gh in with a"
    " token instead, set github_token and github_auth_method: token, then run {configure}"
)
GITHUB_TOO_OLD = "GitHub left as it is: gh on the machine could not report its login state. {old}"

# ---------------------------------------------------------------- the commands, each by name ----

# The folder to open, $1, in the projects directory, $2: dir, file or absent (a link followed), then, where it is no
# folder and the projects directory is there, "listed" and each folder it holds, a link to one not counted.
FOLDER = """set -u
if [ -d "$1" ]; then echo dir; exit 0; fi
if [ -e "$1" ]; then echo file; else echo absent; fi
[ -d "$2" ] || exit 0
echo listed
for f in "$2"/*; do
  if [ -d "$f" ] && [ ! -L "$f" ]; then printf '%s\\n' "${f##*/}"; fi
done
"""
# Each folder given that holds a .git, a checkout's or a worktree's (a link there counts), one a line.
CHECKOUTS = """for d; do
  if [ -e "$d/.git" ] || [ -L "$d/.git" ]; then printf '%s\\n' "$d"; fi
done
"""
# The first line of the file $1, after "there", or "absent" where it is no file.
FIRST_LINE = """if [ ! -e "$1" ] && [ ! -L "$1" ]; then echo absent; exit 0; fi
if line=$(head -n 1 -- "$1" 2>/dev/null); then echo there; printf '%s\\n' "$line"; else echo unreadable; fi
"""
# code's own directory $2 as it resolves on the VM, under the projects directory $1: "link" and each of $2 and the
# folders after it (those from the first below the projects directory down to $2) that is a link, "root" and $1
# resolved, and, where $2 is there, "real" and $2 resolved; tab-separated.
NOTES = """if [ -f "$1" ] && [ ! -L "$1" ]; then echo there; cat -- "$1"; echo; else echo absent; fi
"""
LIVE = re.compile(r"<!-- agent-warehouse:live -->.*?<!-- /agent-warehouse:live -->", re.S)
RESOLVED = """set -u
root=$1; ours=$2; shift 2
for d in "$ours" "$@"; do
  if [ -L "$d" ]; then printf 'link\\t%s\\n' "$d"; fi
done
printf 'root\\t%s\\n' "$(realpath -e -- "$root" 2>/dev/null)"
if [ -e "$ours" ]; then printf 'real\\t%s\\n' "$(realpath -e -- "$ours" 2>/dev/null)"; fi
"""
# The directory $1, made with mode $2 where it is not there (its parents as mkdir -p makes them), one there keeping its
# own: "there" or "made"; "link", and nothing made, where $1 is a link.
DIRECTORY = """set -eu
if [ -L "$1" ]; then echo link; exit 0; fi
if [ -d "$1" ]; then echo there; exit 0; fi
mkdir -p -m "$2" -- "$1"
echo made
"""
# The file $1 given standard input, mode $2: into a file beside it, made by mktemp (0600), then renamed into place,
# so that no reader sees half of it; left where its bytes and its mode are those already: "unchanged" or "written";
# "link", and nothing written, where $1 is a link.
FILE = """set -eu
if [ -L "$1" ]; then echo link; exit 0; fi
if [ -e "$1" ] && [ ! -f "$1" ]; then echo other; exit 0; fi
umask 077
tmp=$(mktemp "$1.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
cat > "$tmp"
if [ -f "$1" ] && [ ! -L "$1" ] && cmp -s "$tmp" "$1" && [ -n "$(find "$1" -prune -perm "$2")" ]; then
  echo unchanged
  exit 0
fi
chmod "$2" "$tmp"
mv -f -- "$tmp" "$1"
trap - EXIT
echo written
"""
REMOVE = """if [ -f "$1" ] && [ ! -L "$1" ] && [ "$(head -n 1 -- "$1")" = "$2" ]; then rm -f -- "$1"; fi
echo removed"""
# Every command code runs on the VM, by name: the reads, and the writes, each in code's own directory alone. The home is
# getent's; every other is one of these scripts, given its values as its arguments.
READS = {
    "home": ("getent", "passwd"),
    "folder": FOLDER,
    "resolved": RESOLVED,
    "checkouts": CHECKOUTS,
    "first-line": FIRST_LINE,
    "notes": NOTES,
}
WRITES = {"directory": DIRECTORY, "file": FILE, "remove": REMOVE}
# Every command code runs here, by name, beside the window's (the registry's own): the editor's command asked its
# version, or its extensions, and the extension installed, which is the list's fifth write.
HERE = {
    "version": ("--version",),
    "extensions": ("--list-extensions",),
    "install": ("--install-extension", REMOTE_SSH),
}


class Failed(Exception):
    """The window not opened: the sentence that says why, with no "error: " before it; refused where nothing was
    written (exit 1), else failed (exit 2); and the matter of NEXT STEPS a deploy says it under."""

    def __init__(self, sentence: str, *, refused: bool = True, matter: str = MATTER) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.refused = refused
        self.matter = matter


@dataclasses.dataclass(frozen=True)
class Asked:
    """What a run of code asks: the VM's name, --project's folder ("" for the whole projects directory), --editor's
    key ("" for the editor setting's), --session's ID ("" without), --take-over, the settings --set gave, the
    folder a repository sync carries from and its word (cli/started.py's source; None for none), and whether the
    agents' server started the run (agent), whose sync carries no ignored file."""

    name: str
    project: str = ""
    editor: str = ""
    session: str = ""
    take_over: bool = False
    given: tuple[str, ...] = ()
    source: tuple[str, str] | None = None
    agent: bool = False


def _values(values: Mapping[str, object]) -> dict[str, object]:
    return {name: getattr(value, "value", value) for name, value in values.items()}


def editor_of(asked: Asked, settings: Mapping[str, object]) -> str:
    """The key of the editor that opens the window: --editor's, else the setting's. Failed for one code cannot open,
    said by where it came from."""
    setting = str(settings.get("editor") or "")
    key = asked.editor or setting
    if key not in EDITORS:
        given = (
            f'--editor is "{key}"'
            if asked.editor
            else said(
                'The editor setting is "{key}" ({settings} says where it is set)',
                {"key": key, "settings": Line("settings", {"name": "editor"}, host_flag="")},
            )
        )
        raise Failed(f"{given}, which code cannot open: it opens {' or '.join(EDITORS)}.")
    return key


def before(asked: Asked, settings: Mapping[str, object]) -> str:
    """What is refused before anything is read: the editor (editor_of), the managed SSH file switched off, a setting
    to carry that is never carried (carry.refused) and a repository sync's bound that is no size (repository.refused).
    The editor's key."""
    key = editor_of(asked, settings)
    never = carry.refused(settings) or repository.refused(settings, asked)
    if never:
        raise Failed(never)
    if settings.get("claude_ssh_config") is False:
        raise Failed(
            "claude_ssh_config is false, so this project keeps no SSH alias for the VM and has nothing to hand"
            f" {EDITORS[key]['name']}. Set it true, or open the VM by address yourself."
        )
    return key


def zone(environ: Mapping[str, str], localtime: str = "/etc/localtime", named: str = "/etc/timezone") -> str:
    """The time zone the Claude terminal says times in: TZ, then the zone /etc/localtime links into a zoneinfo directory
    for, then /etc/timezone where it is a file; a zone's name alone, else UTC (code.yml's code_timezone)."""
    found = [environ.get("TZ", ""), os.path.realpath(localtime) if os.path.lexists(localtime) else ""]
    if os.path.isfile(named):
        try:
            found.append(Path(named).read_text(errors="replace"))
        except OSError:
            pass
    for each in found:
        name = ZONE_PREFIX.sub("", each.strip(), count=1)
        if ZONE.fullmatch(name):
            return name
    return "UTC"


def which(names: Sequence[str], environ: Mapping[str, str], every: bool) -> list[str]:
    """What `which` (every: `which -a`) prints for names on environ's PATH: each name's programs in the order of PATH,
    the first alone unless every."""
    folders = [folder for folder in str(environ.get("PATH", "")).split(os.pathsep) if folder]
    found: list[str] = []
    for name in names:
        for folder in folders:
            path = os.path.join(folder, name)
            if os.path.isabs(path) and os.path.isfile(path) and os.access(path, os.X_OK):
                found.append(path)
                if not every:
                    break
    return list(dict.fromkeys(found))


def editor_settings(settings: Mapping[str, object], environ: Mapping[str, str]) -> dict[str, object]:
    """Where the person's settings of SETTINGS_FAMILY's editor are and what they hold, read and never written: its
    settings file's setting, else the first place the editor itself would put them that is there; the text None where
    it could not be read."""
    given = str(settings.get("vscode_user_settings_file") or "")
    home = str(environ.get("HOME", ""))
    places = [f"{environ['VSCODE_APPDATA']}/Code/User/settings.json"] if environ.get("VSCODE_APPDATA") else []
    if home.startswith("/"):
        places.append(str(paths.config_home(environ) / "Code" / "User" / "settings.json"))
        places += [f"{home}/{place}" for place in SETTINGS_PLACES]
    path = os.path.expanduser(given) if given else next((place for place in places if os.path.exists(place)), "")
    exists = bool(path) and os.path.exists(path)
    text: str | None = ""
    if exists:
        try:
            text = Path(path).read_text(errors="replace")
        except OSError:
            text = None
    return {"settings_file": path, "settings_exists": exists, "settings_text": text}


def below(files_dir: str, root: str) -> list[str]:
    """The folders from the first below the projects directory down to code's own, by name: none for one outside it."""
    ours, top = posixpath.normpath(files_dir), posixpath.normpath(root)
    return ours[len(top) + 1 :].split("/") if ours.startswith(top.rstrip("/") + "/") else []


def home_checked(lines: Sequence[str], user: str, name: str) -> str:
    """user's home on the VM name, from getent's line: Failed where it is none, or no plain absolute path."""
    try:
        home = home_of(lines, user)
    except ValueError as error:
        raise Failed(f"{user}'s home on {name} could not be read: {error}.") from None
    if CONTROL.search(home):
        raise Failed(
            f"{user}'s home on {name} is no plain absolute path, so code neither says it nor hands it to the editor."
            " Set vm_projects_dir to the projects directory there instead."
        )
    return home


def _plain_absolute(path: str) -> bool:
    return path.startswith("/") and not CONTROL.search(path)


def _why(result: runner.Result) -> str:
    """Why a command on the VM did not answer, as one line."""
    if isinstance(result, runner.Done):
        return one_line(result.said, 300) or f"it ended with exit {result.status}"
    return one_line(getattr(result, "said", "") or getattr(result, "why", "") or "it did not answer", 300)


class Opening:
    """One window's run: the VM found, reached, its folder settled, its alias written, the editor's plan made and
    applied, and the window opened, each a step of the run's editor stage."""

    def __init__(
        self, ctx: Context, host: fleet.Host, asked: Asked, key: str, route: routes.Route | None = None
    ) -> None:
        self.ctx, self.host, self.asked, self.key, self.route = ctx, host, asked, key, route
        self.editor = EDITORS[key]
        self.settings = self._own(host.values)
        self.machine: str | None = None
        self.step_open = ""
        self.target: fleet.Target | None = None
        self.reached: runner.Target | None = None
        self.github_held = ""
        self.github_go: bool | None = None
        self.project = asked.project
        self.handoff = handoff.Handoff(self, asked.session)
        self.carry = carry.Carry(self)
        self.repository = repository.Sync(self)

    def _own(self, values: Mapping[str, object]) -> dict[str, object]:
        settings = _values(values)
        if settings.get(GITHUB_APP) is True:
            settings[GITHUB_APP] = github_app_on(True, self.host.fleet.controller)
        return settings

    def _kept(self, names: Sequence[str]) -> None:
        """The settings with what the VM keeps switched off (names, its record's: configure.vm_settings), and the
        sessions, the carry and the sync made again from them, where it keeps any the run did not give itself."""
        values = vm_settings(self.host.values, names)
        if values is not self.host.values:
            self.settings = self._own(values)
            self.handoff = handoff.Handoff(self, self.asked.session)
            self.carry = carry.Carry(self)
            self.repository = repository.Sync(self)

    # ------------------------------------------------------------ what is said ----

    @property
    def editor_name(self) -> str:
        return str(self.editor["name"])

    async def _stand_back(self, target: fleet.Target) -> None:
        """Another computer's line on the VM met by machine_claims' rule (claims.stand_back): said, or Failed."""
        import asyncio

        try:
            mine = await asyncio.to_thread(claims.this, self.ctx.job)
        except fleet.Refused as refused:
            raise Failed(refused.sentence) from None
        rule, over, line = str(self.settings["machine_claims"]), self.asked.take_over, self.takes_over()
        try:
            met = claims.stand_back(self.asked.name, target.record, mine, rule, over, line)
        except claims.Claimed as claimed:
            settings = self.asked.given
            sentence = claims.said(self.asked.name, claimed.met, rule, over, line, writes=False, settings=settings)
            raise Failed(sentence) from None
        if met:
            report.say(self.ctx, self.machine, MATTER, met, "")

    def again(self) -> Line:
        """The code line that opens this window again: its --project, and --editor where it is not the setting's."""
        values: dict[str, object] = {"name": self.asked.name}
        if self.asked.project:
            values["project"] = self.asked.project
        if self.asked.editor and self.asked.editor != str(self.settings.get("editor") or ""):
            values["editor"] = self.asked.editor
        return Line("code", values, host_flag=self.host.host_flag)

    def takes_over(self) -> Line:
        """The run's own line with --take-over: what machine_claims: refuse offers (claims.again)."""
        asked = {"project": self.asked.project, "editor": self.asked.editor, "session": self.asked.session}
        return claims.again("code", asked, self.host.host_flag, name=self.asked.name)

    def start(self) -> Line:
        """The deploy that starts the VM and opens this window: its --project where a deploy opens one (deploy_code)."""
        values: dict[str, object] = {"names": [self.asked.name], "start": True}
        if self.asked.project and self.settings.get("deploy_code") is True:
            values["project"] = self.asked.project
        return Line("deploy", values, host_flag=self.host.host_flag)

    def step(self, key: str, outcome: str | None = None, why: str = "") -> None:
        """A step of the editor stage begun, or ended so, for the VM (the run's own before it is found)."""
        extra: dict[str, object] = {"stage": STAGE}
        if outcome is not None:
            extra["outcome"] = outcome
        if why:
            extra["why"] = why
        self.step_open = "" if outcome is not None else key
        self.ctx.emit("step", self.machine, key, **extra)

    def failed(self, why: str) -> None:
        """The stage failed for the VM, its open step with it, and the VM's end; before the VM was found, the run's own
        stage, which ends the step open in it."""
        if self.machine is None:
            self.ctx.emit("stage", None, STAGE, outcome="failed", why=why)
            return
        if self.step_open:
            self.step(self.step_open, "failed", why)
        self.ctx.emit("stage", self.machine, STAGE, outcome="failed", why=why)
        self.ctx.emit("end", self.machine, why, outcome="failed")

    # ------------------------------------------------------------ the machine's commands ----

    async def on_machine(self, name: str, words: Sequence[str], stdin: bytes | None = None) -> runner.Result:
        """The command READS or WRITES names, given words, run on the VM as its account: the one way code runs one."""
        assert self.reached is not None
        if name in READS:
            fixed = READS[name]
        elif name in WRITES:
            fixed = WRITES[name]
        else:
            raise ValueError(f"{name} is no command code runs on a VM")
        command = [*fixed, *words] if isinstance(fixed, tuple) else ["sh", "-c", fixed, "sh", *words]
        return await runner.run(self.ctx.job, self.reached, command, stdin, QUICK, dict(self.host.environ))

    def ssh_failed(self, result: runner.Result, reach: str) -> Failed:
        """SSH to the VM failed: said with what ssh said, and how to see why."""
        user = self.target.user if self.target is not None else ""
        return Failed(
            f"{self.asked.name} is running at {reach}, but SSH to it as {user} failed, so {self.editor_name} could not"
            f" connect either: {_why(result)}. A VM that has just booted can need another minute; `ssh"
            f" {self.asked.name}` shows why.",
            refused=False,
        )

    async def read(self, name: str, words: Sequence[str], reach: str) -> runner.Done:
        result = await self.on_machine(name, words)
        if not isinstance(result, runner.Done):
            raise self.ssh_failed(result, reach)
        return result

    async def write(self, name: str, words: Sequence[str], stdin: bytes | None = None) -> None:
        result = await self.on_machine(name, words, stdin)
        if not (isinstance(result, runner.Done) and result.status == 0):
            raise Failed(
                f"{words[0]} on {self.asked.name} could not be written: {_why(result)}.".replace("..", "."),
                refused=False,
            )
        if result.lines[-1:] == ("link",):
            raise Failed(self._linked(words[0]), refused=False)
        if result.lines[-1:] == ("other",):
            raise Failed(
                f"{plain_text(words[0])} on {self.asked.name} is not a file: code writes a file only where there is"
                " none or a file, so nothing was written there. Remove it.",
                refused=False,
            )

    def _linked(self, path: str) -> str:
        return (
            f"{plain_text(path)} on {self.asked.name} is a link inside code's own directory: code writes only in a"
            " directory of its own, never where a link leads, so nothing was written there. Remove the link."
        )

    async def no_links(self, paths: Sequence[str], where: str) -> None:
        """Failed, before any of paths is written, where one is a link (RESOLVED's look, each of paths given after its
        first two words)."""
        found = await self.read("resolved", [paths[0], paths[0], *paths], where)
        fields = [line.split("\t", 1) for line in found.lines]
        if found.status != 0 or any(len(each) != 2 for each in fields):
            raise self.ssh_failed(found, where)
        links = [value for key, value in fields if key == "link"]
        if links:
            raise Failed(self._linked(links[0]), refused=False)

    # ------------------------------------------------------------ this computer's commands ----

    async def here(self, name: str, program: str, seconds: float) -> tuple[int | None, str, str]:
        """program given HERE's words of name, as a child of the run's: its exit status (None past seconds), what it
        printed and what it said, plain."""
        import asyncio

        from ..runs import children

        argv = [program, *HERE[name]]
        pipe = asyncio.subprocess.PIPE
        try:
            process = await children.start(
                self.ctx.job,
                argv,
                children.GROUP,
                dict(self.host.environ),
                asyncio.subprocess.DEVNULL,
                pipe,
                pipe,
                children.PROGRAM,
            )
        except OSError as error:
            return 127, "", f"{program}: {error.strerror or error}"
        try:
            out, err = await asyncio.wait_for(process.communicate(), seconds)
        except TimeoutError:
            runner._kill(process)
            await process.wait()
            return None, "", f"no answer within {seconds:g} s"
        except BaseException:
            runner._kill(process)
            raise
        return process.returncode, plain_text(out.decode(errors="replace")), plain_text(err.decode(errors="replace"))

    # ------------------------------------------------------------ the steps ----

    async def find(self) -> fleet.Target:
        """The VM from a live read that changes nothing: the fleet's own, running, with an address and its key filed; or
        the machine machines.yml lists of the name (listed)."""
        import asyncio

        name = self.asked.name
        try:
            found = await asyncio.to_thread(fleet.requested, self.host, (name,), change=False)
        except fleet.Refused as refused:
            self.step("find")
            raise Failed(refused.sentence) from None
        for line in found.said:
            report.say(self.ctx, None, "fleet", line, "")
        [target] = found.targets
        self.target = target
        self.machine = target.identity
        self.ctx.emit("stage", self.machine, STAGE, name=name)
        self.step("find")
        if target.kind == fleet.MACHINE:
            return await self.listed(target)
        self._kept(kept_off(target.record))
        why = fleet.refusal(target)
        if why:
            raise Failed(f"Not opening {name}: {why}")
        if target.runs_unread:
            values = {"name": name, "why": one_line(target.runs_unread, None), "again": self.again()}
            raise Failed(said(RUNS_UNREAD, values))
        if not target.running:
            raise Failed(
                said(
                    "{name} is stopped, so there is nothing to connect to: {start} starts it; then run this again,"
                    " {again}.",
                    {"name": name, "start": self.start(), "again": self.again()},
                ),
                matter=STOPPED_MATTER,
            )
        await self._stand_back(target)
        if not target.address:
            raise Failed(
                said(
                    "{name} is running and reported no address, so there is nothing to connect to: {status} shows the"
                    " fleet; wait for its guest agent, and run this again.",
                    {"name": name, "status": Line("status", {}, host_flag=self.host.host_flag)},
                )
            )
        try:
            layer1.key_filed(runner.KNOWN_HOSTS, target.identity, name, self.host.host_flag)
        except layer1.Refused as refused:
            raise Failed(f"{name}: {one_line(str(refused), None)}") from None
        self.step("find", "done")
        return target

    async def listed(self, target: fleet.Target) -> fleet.Target:
        """target, a machine machines.yml lists, found: no record, claim or state of Proxmox's to read, its host key
        filed under its identity, the fleet's vault's taken first (fleet_keys.taken; why not, said); Failed with the
        deploy that adopts it and files one, where none is."""
        import asyncio

        why = await asyncio.to_thread(fleet_keys.taken, self.host, [target.identity])
        if why:
            report.say(self.ctx, None, "fleet", why, "")
        try:
            filed = hostkeys.kept(runner.KNOWN_HOSTS, target.identity)
        except hostkeys.Refused as refused:
            raise Failed(f"{target.name}: {one_line(str(refused), None)}") from None
        if not filed:
            adopts = Line("deploy", {"names": [target.name]}, host_flag="")
            raise Failed(said(UNFILED, {"name": target.name, "identity": target.identity, "deploy": adopts}))
        self.step("find", "done")
        return target

    async def reach(self, target: fleet.Target) -> tuple[routes.Route, aliases.Rules, aliases.Alias, str, str]:
        """The route settled and the VM's Target taken from it, its account's home read from the password database
        where vm_projects_dir does not say the projects directory outright: the route, the alias's rules and record
        (its workspace still empty), where the editor reaches the VM (the alias's HostName) and the home ("" unread)."""
        self.step("reach")
        try:
            vms = target.kind != fleet.MACHINE
            route = self.route if self.route is not None else await routes.settle(self.ctx, self.host, vms=vms)
            [reached] = await route.targets([target])
            await route.ensure(reached)
        except routes.Refused as refused:
            raise Failed(f"{self.asked.name}: {refused.sentence}") from None
        self.reached = reached
        rules = aliases.Rules.of(self.host, (target.name,), through=route.through)
        listed = target.kind == fleet.MACHINE
        alias = aliases.Alias(target.name, target.address, target.user, target.identity, listed=listed)
        where = aliases.hostname(alias, rules)
        home = ""
        if not str(self.settings.get("vm_projects_dir") or "") or self.handoff.on or self.carry.on:
            done = await self.read("home", [target.user], where)
            if done.status != 0:
                raise self.ssh_failed(done, where)
            home = home_checked(done.lines, target.user, target.name)
        self.step("reach", "done")
        return route, rules, alias, where, home

    async def read_sessions(self, home: str) -> None:
        """The handoff's reads, refused where it refuses: with --session, its checkout becomes the folder. Then the
        carry's."""
        self.step("read-sessions")
        if self.handoff.on or self.carry.on:
            terminal = self.settings.get("editor_claude_terminal") is not False
            root = sessions.projects_dir(self.settings.get("vm_projects_dir"), home)
            files_dir = sessions.just_code_dir(root, self.settings.get("editor_files_dir") or "")
            try:
                if self.handoff.on:
                    cap = self.handoff.before(terminal, bool(self.editor.get("window_tasks")))
                    found = await self.handoff.read(home, root, files_dir, self.asked.project, cap)
                    self.project = found or self.project
                if self.carry.on:
                    await self.carry.read(home, root, files_dir)
            except handoff.Stopped as stopped:
                raise Failed(stopped.sentence, refused=stopped.refused) from None
        self.step("read-sessions", "done")

    async def folder(self, home: str, where: str) -> dict[str, Any]:
        """The folder to open and code's own directory, settled and held to their rules, and looked for on the VM: the
        projects directory (root), the folder (target), code's directory (files_dir) and the folders below the projects
        directory down to it (below), the Claude terminal (terminal), whether anything goes into code's directory
        (writes), the editor's task (task_written) and the session notes (notes), and where the notes go."""
        self.step("folder")
        name = self.asked.name
        root = sessions.projects_dir(self.settings.get("vm_projects_dir"), home)
        project = self.project
        target = root + (f"/{project}" if project else "")
        files_dir = sessions.just_code_dir(root, self.settings.get("editor_files_dir") or "")
        terminal = self.settings.get("editor_claude_terminal") is not False
        claude = str(self.editor.get("claude_terminal") or "none")
        under = below(files_dir, root)
        helper = posixpath.join(files_dir, HELPERS, START_HELPER)
        task_written = terminal and claude == "listed" and bool(under) and bool(HELPER_PATH.fullmatch(helper))
        notes_on = self.settings.get("editor_session_notes") is not False
        notes = (terminal or not self.editor.get("window_tasks")) and notes_on
        writes = (terminal and claude == "started") or task_written or notes or bool(self.handoff.plan.get("sessions"))
        writes = writes or self.carry.writes or self.repository.on
        sessions_on = self.handoff.on or self.carry.on
        if not _plain_absolute(root):
            raise Failed(
                f'vm_projects_dir is a path on the VM, and must be one plain absolute one, not "{plain_text(root)}":'
                f" {self.editor_name} is handed it as written."
            )
        if terminal or sessions_on or writes:
            if not _plain_absolute(files_dir):
                raise Failed(
                    f"editor_files_dir is a path on the VM, and must be one plain absolute one, not"
                    f' "{plain_text(files_dir)}": {self.editor_name} is handed it as written.'
                )
            if posixpath.normpath(files_dir) == "/":
                raise Failed(
                    "editor_files_dir is /, the whole of the VM: name a directory of its own for the files code keeps."
                )
            if posixpath.normpath(files_dir) == posixpath.normpath(root):
                raise Failed(
                    f"editor_files_dir is the projects directory, {root}, whose folders are the projects; name a"
                    " directory of its own."
                )
            if terminal and posixpath.normpath(files_dir) == posixpath.normpath(target):
                raise Failed(f"{files_dir} on {name} is where code keeps its own files, not a project.")
        found = await self.read("folder", [target, root], where)
        lines = list(found.lines)
        if found.status != 0 or not lines:
            raise self.ssh_failed(found, where)
        if lines[0] != "dir":
            raise Failed(self._missing(lines, root, target))
        folders = [posixpath.join(root, *under[:depth]) for depth in range(1, len(under) + 1)]
        if writes:
            await self.resolved(root, files_dir, folders, where)
        if writes and under:
            checkouts = await self.read("checkouts", folders, where)
            if checkouts.status != 0:
                raise self.ssh_failed(checkouts, where)
            if checkouts.lines:
                raise Failed(
                    f"{files_dir}, code's own directory on {name} (editor_files_dir), is inside the checkout"
                    f" {plain_text(checkouts.lines[0])}: code writes beside the repositories, never in one. Set"
                    " editor_files_dir to a directory outside every checkout."
                )
        self.step("folder", "done")
        return {
            "root": root,
            "target": target,
            "files_dir": files_dir,
            "below": under,
            "terminal": terminal,
            "writes": writes,
            "task_written": task_written,
            "notes": notes,
            "notes_dir": f"{files_dir}/session",
            "notes_file": f"{files_dir}/session/{name}-session.md",
        }

    async def resolved(self, root: str, files_dir: str, folders: Sequence[str], where: str) -> None:
        """code's own directory read as it resolves on the VM: Failed where it, or a folder on the way to it below the
        projects directory, is a link, or where one written inside the projects directory resolves outside it."""
        name = self.asked.name
        found = await self.read("resolved", [root, files_dir, *folders], where)
        fields = [line.split("\t", 1) for line in found.lines]
        if found.status != 0 or any(len(each) != 2 for each in fields):
            raise self.ssh_failed(found, where)
        links = [value for key, value in fields if key == "link"]
        if links:
            raise Failed(
                f"{plain_text(links[0])} on {name} is a link, on the way to code's own directory (editor_files_dir,"
                f" {files_dir}): code writes only in a directory of its own, never where a link leads. Remove the"
                " link, or set editor_files_dir to a directory that is none."
            )
        real = dict(fields)
        if (
            folders
            and real.get("real")
            and real.get("root")
            and not posixpath.normpath(real["real"]).startswith(posixpath.normpath(real["root"]).rstrip("/") + "/")
        ):
            raise Failed(
                f"{files_dir}, code's own directory on {name}, resolves to {plain_text(real['real'])}, outside the"
                f" projects directory {root}: code writes only in a directory of its own there."
            )

    def _missing(self, lines: Sequence[str], root: str, target: str) -> str:
        """Why the folder is not there, with what the projects directory holds (code.yml's "Fail when the folder is not
        there")."""
        name, project = self.asked.name, self.project
        listed = "listed" in lines
        names = sorted(plain_text(each) for each in lines[lines.index("listed") + 1 :]) if listed else []
        configure = Line("deploy", {"names": [name], "only": "configure"}, host_flag=self.host.host_flag)
        if project and lines[0] == "file":
            return f"{target} on {name} is a file, not a project folder."
        if project and names:
            close = [each for each in names if each.lower() == project.lower()]
            hint = (
                f"Did you mean {' or '.join(close)}? Folder names are case-sensitive."
                if close
                else f"The projects there are: {', '.join(names)}."
            )
            return f"There is no project named {project} in {root} on {name}. {hint}"
        if project and listed:
            return said("{root} on {name} holds no projects yet. {configure} clones your repositories into it.",
                        {"root": root, "name": name, "configure": configure})  # fmt: skip
        return said(
            "{root} does not exist on {name} yet: the VM has not been configured, or vm_projects_dir points somewhere"
            " else. {configure} creates it and clones your repositories into it.",
            {"root": root, "name": name, "configure": configure},
        )

    async def alias(self, route: routes.Route, rules: aliases.Rules, target: fleet.Target, root: str) -> None:
        self.step("alias")
        assert self.reached is not None
        try:
            await aliases.one(self.ctx, self.host, route, target, self.reached, rules, root)
        except aliases.Refused as refused:
            raise Failed(refused.sentence) from None
        self.step("alias", "done")

    async def read_repo(self, settled: Mapping[str, Any]) -> None:
        """What a repository sync would carry, read and said (repository.Sync's read), never the run's end."""
        self.step("read-repo")
        await self.repository.read(settled)
        self.step("read-repo", "done")

    async def probe(self, settled: Mapping[str, Any], where: str) -> dict[str, object]:
        """What the editor's check finds here, and of the editor's own on the VM: its command (which), each one's
        version where the row asks it, the editor's settings, and its task file's first line."""
        candidates = [str(each) for each in self.editor.get("cli_candidates") or ()]
        every = bool(self.editor.get("version_re"))
        found = which(candidates, self.host.environ, every)
        probe: dict[str, object] = {"which": found}
        if every:
            # Each asked in which's order, up to one that says what the row asks: pick_cli takes that first one, and no
            # command after it is started at all.
            versions = []
            for path in found:
                status, out, _ = await self.here("version", path, VERSION_SECONDS)
                if status == 0:
                    versions.append([path, out.rstrip("\n")])
                    if re.match(str(self.editor["version_re"]), versions[-1][1]):
                        break
            probe["versions"] = versions
        if self.editor.get("family") == SETTINGS_FAMILY:
            probe.update(editor_settings(self.settings, self.host.environ))
        if settled["task_written"]:
            probe["tasks_head"] = await self.tasks_head(settled, where)
        return probe

    async def tasks_head(self, settled: Mapping[str, Any], where: str) -> str | None:
        """The first line of the editor's task file in code's directory, None where nothing is there; one that is there
        but cannot be read is someone else's ("", no marker), left and said by the plan, never taken for absent."""
        head = await self.read("first-line", [posixpath.join(settled["files_dir"], TASKS)], where)
        lines = list(head.lines)
        if head.status != 0 or lines[:1] not in (["absent"], ["there"], ["unreadable"]):
            raise self.ssh_failed(head, where)
        if lines[0] == "absent":
            return None
        return lines[1] if lines[0] == "there" and len(lines) > 1 else ""

    def github_web(self) -> bool:
        """Whether the settings have gh signed in by GitHub's device flow: github_auth on, its method not token, and the
        GitHub App's opt-in off, under which its mint signs gh in instead (§16.10)."""
        return self.github_signs_in() and self.settings.get("github_app") is not True

    def github_signs_in(self) -> bool:
        """Whether the settings have gh signed in where it is not: github_auth on, its method not token."""
        return self.settings.get("github_auth") is not False and self.settings.get("github_auth_method") != "token"

    async def github_decided(
        self, target: fleet.Target, settled: Mapping[str, Any], where: str, route: routes.Route
    ) -> None:
        """GitHub's step of a Claude terminal the window starts under github_signs_in, where the VM's gh holds no login
        GitHub checked (device.held, read first): a gh too old to say held (github_held); under the GitHub App's opt-in
        the mint's line held, or for a login not the App's, its own; else this run's mark of a count written, the fleet
        counted once as aw login counts it, target left out; under ten the go written (github_go True), else
        github_held; the mark removed on every way out."""
        from ..guest.signin import github as device
        from . import signin_github

        self.github_held, self.github_go = "", None
        if not (settled["terminal"] and self.editor.get("claude_terminal") == "started" and self.github_signs_in()):
            return
        assert self.reached is not None
        env = dict(self.host.environ)
        login = Line("login", {"names": [target.name], "only": signin_github.NAME}, host_flag=self.host.host_flag)
        marked, counting = False, self.helper(settled, device.COUNTING + self.ctx.job.id)
        try:
            state = await device.held(self.ctx.job, self.reached, env)
            if state == device.SIGNED_IN:
                return
            if state == device.TOO_OLD:
                self.github_held, self.github_go = GITHUB_TOO_OLD.format(old=github_too_old_said(True)), False
                return
            if not self.github_web():
                configure = Line(
                    "deploy", {"names": [target.name], "tags": "github_projects"}, host_flag=self.host.host_flag
                )
                own = said(GITHUB_OWN, {"configure": configure}) if state == device.OWN else ""
                self.github_held, self.github_go = own or GITHUB_MINT.format(mint=MINT), False
                return
            await self.no_links([posixpath.dirname(counting), counting, self.helper(settled, device.GO)], where)
            marked = True
            await self.marked(settled)
            pool = await signin_github.GitHub(self.host, route).counted()
            go = device.go_file(self.settings)
            found = await device.count(self.ctx.job, pool, env=env, own=(target.name,), go=go)
        except (fleet.Refused, routes.Refused, runner.Refused, ProxmoxError, TransportError, OSError) as error:
            why = one_line(str(getattr(error, "sentence", "") or error), 300).rstrip(".") or type(error).__name__
            self.github_held = said(GITHUB_UNCOUNTED, {"why": why, "login": login})
        else:
            if found.number <= device.TEN:
                await self.write("file", [self.helper(settled, device.GO), "0600"], f"{self.ctx.job.id}\n".encode())
                self.github_go = True
                return
            self.github_held = said(GITHUB_PAST_TEN, {"number": found.number, "login": login})
        finally:
            if marked:
                with contextlib.suppress(Exception):
                    await self.on_machine("remove", [counting, self.ctx.job.id])
        self.github_go = False

    def helper(self, settled: Mapping[str, Any], name: str) -> str:
        """The path on the VM of name in the helpers of code's own directory (GitHub's go and marks)."""
        return posixpath.join(settled["files_dir"], HELPERS, name)

    async def marked(self, settled: Mapping[str, Any]) -> None:
        """This run's own mark of a count under way (COUNTING and its ID), before the count reads the fleet, its path
        and the go's looked at first: code's own directory and its helpers made where new (as the directory step
        makes them), then the mark, 0600, with this run's ID, so that its time is this run's and it is its own."""
        from ..guest.signin import github as device

        files_dir, mark = settled["files_dir"], self.helper(settled, device.COUNTING + self.ctx.job.id)
        await self.write("directory", [files_dir, "0755"])
        await self.write("directory", [posixpath.dirname(mark), "0755"])
        await self.write("file", [mark, "0600"], f"{self.ctx.job.id}\n".encode())

    def plan(
        self, target: fleet.Target, settled: Mapping[str, Any], where: str, probe: Mapping[str, object]
    ) -> dict[str, Any]:
        """The editor's plan of the window, from code.yml's inputs, as the registry returns it: unchanged."""
        setting = str(self.settings.get("editor") or "")
        flag = f" --editor {self.key}" if self.key != setting else ""
        scopes = self.settings.get("github_login_scopes") or ()
        assert isinstance(scopes, (list, tuple))
        inputs = {
            "vm": vm_of(target),
            "target": settled["target"],
            "root": settled["root"],
            "files_dir": settled["files_dir"],
            "project": self.project,
            "reach": where,
            "terminal": settled["terminal"],
            "notes": settled["notes"],
            "notes_file": settled["notes_file"],
            "notes_dir": settled["notes_dir"],
            "program": PRODUCT,
            "task_written": settled["task_written"],
            "editor_flag": flag,
            "host_flag": f" --host {self.host.host_flag}" if self.host.host_flag else "",
            "helpers": list(HELPER_NAMES),
            "probe": dict(probe),
            "remote_control": self.settings.get("claude_code_remote_control") is not False,
            "github_signed_in": self.github_web(),
            "github_user": self.settings.get("github_username") != "",
            "github_held": self.github_held,
            "clone_protocol": str(self.settings.get("github_projects_clone_protocol") or "https"),
            "login_scopes": ",".join(str(each) for each in scopes),
            "remote_control_unit": remote_control.unit(self.settings),
            "timezone": zone(self.host.environ),
            **self.handoff.inputs(settled["root"], settled["target"]),
        }
        try:
            return registry.editor_open_plan(self.key, EDITORS, inputs)
        except ValueError as error:
            raise Failed(f"{self.editor_name}'s window could not be planned: {one_line(str(error), 300)}") from None

    async def editor_here(
        self, target: fleet.Target, settled: Mapping[str, Any], where: str, route: routes.Route
    ) -> dict[str, Any]:
        """The editor on this computer, and the plan of its window, refused where it refuses; given the extension it
        lacks, for SETTINGS_FAMILY's; then GitHub's step decided over route (github_decided) and the window planned
        again where it is held."""
        self.step("editor-here")
        probe = await self.probe(settled, where)
        plan = self.plan(target, settled, where, probe)
        if plan["refusals"]:
            raise Failed(" ".join(plan["refusals"]))
        if self.editor.get("family") == SETTINGS_FAMILY:
            program = plan["launch"][0]
            status, out, err = await self.here("extensions", program, EXTENSIONS_SECONDS)
            if status != 0:
                raise Failed(f"`{program} --list-extensions` failed: {one_line(err, 300) or f'exit {status}'}.",
                             refused=False)  # fmt: skip
            if REMOTE_SSH not in [line.strip().lower() for line in out.splitlines()]:
                status, _, err = await self.here("install", program, INSTALL_SECONDS)
                if status != 0:
                    why = one_line(err, 300) or f"exit {status}"
                    raise Failed(f"`{program} --install-extension {REMOTE_SSH}` failed: {why}.", refused=False)
        await self.github_decided(target, settled, where, route)
        if self.github_held:
            plan = self.plan(target, settled, where, probe)
        self.step("editor-here", "done")
        return plan

    async def directory(self, settled: Mapping[str, Any], plan: Mapping[str, Any], where: str) -> None:
        """code's own directory on the VM, where anything goes into it: 0755 where new, one there keeping its mode; then
        every path the notes and the plan write in it looked at, a link at any stopping them all (no_links)."""
        self.step("directory")
        files_dir = settled["files_dir"]
        if settled["writes"]:
            await self.write("directory", [files_dir, "0755"])
        paths = [settled["notes_dir"], settled["notes_file"]] if settled["notes"] else []
        paths += [posixpath.join(files_dir, each["path"]) for each in plan["vm_writes"]]
        paths += [posixpath.join(files_dir, HELPERS, name) for name in HELPER_NAMES if name in plan["helpers"]]
        if paths:
            await self.no_links(paths, where)
        self.step("directory", "done")

    async def window(self, settled: Mapping[str, Any], plan: Mapping[str, Any]) -> None:
        """The plan applied - its directories, the helpers it names and its files, in code's own directory, each path
        looked at by the directory step - and the window opened by the registry's command, then what the plan says."""
        import asyncio
        import time

        from ..runs import children

        self.step("window")
        files_dir = settled["files_dir"]
        writes = list(plan["vm_writes"])
        for each in writes:
            if each["kind"] == "directory":
                await self.write("directory", [posixpath.join(files_dir, each["path"]), each["mode_if_new"]])
        for name in HELPER_NAMES:
            if name in plan["helpers"]:
                await self.write(
                    "file", [posixpath.join(files_dir, HELPERS, name), "0644"], (FILES / name).read_bytes()
                )
        for each in writes:
            if each["kind"] == "file":
                path = posixpath.join(files_dir, each["path"])
                await self.write("file", [path, each["mode"]], each["content"].encode())
        launch = [str(word) for word in plan["launch"]]
        try:
            process = children.outlive(self.ctx.job, launch, dict(self.host.environ))
        except OSError as error:
            raise Failed(f"`{launch[0]}` could not be started: {error.strerror or error}.", refused=False) from None
        end = time.monotonic() + LAUNCH_GRACE
        while process.poll() is None and time.monotonic() < end:
            await asyncio.sleep(0.05)
        if process.returncode not in (None, 0):
            raise Failed(f"`{launch[0]}` ended with exit {process.returncode}, so no window opened.", refused=False)
        parts = (*plan["report"], self.handoff.said(), self.carry.said(), *plan["report_end"])
        text = " ".join(each for each in parts if each).strip()
        report.say(self.ctx, self.machine, MATTER, text, "")
        self.step("window", "done")

    async def copy_sessions(self) -> None:
        """The handoff's writes: the copies, and with --session the checkout's fast-forward. Then the carry's."""
        self.step("copy-sessions")
        try:

            def say(text: str) -> None:
                report.say(self.ctx, self.machine, MATTER, text, "")

            await self.handoff.write(say)
            await self.carry.write()
        except handoff.Stopped as stopped:
            raise Failed(stopped.sentence, refused=stopped.refused) from None
        self.step("copy-sessions", "done")

    async def carry_repo(self) -> None:
        """What the repository sync read carried and said (repository.Sync's carry), never the run's end but where it
        carries --session's repository and its checkout there is not at the session's commit (Sync.unmoved)."""
        self.step("carry-repo")
        await self.repository.carry()
        branch = str((self.handoff.plan.get("session") or {}).get("branch") or "")
        unmoved = self.repository.unmoved(self.asked.session, branch, self.handoff.commit)
        if unmoved:
            raise Failed(unmoved, refused=False)
        self.step("carry-repo", "done")

    async def notes(
        self, target: fleet.Target, settled: Mapping[str, Any], plan: Mapping[str, Any], through: bool, where: str
    ) -> None:
        """The session notes, where they are on: the live section of those there kept, the rest rendered for target
        (notes_text), the directory 0700 where new and the file 0600, both in code's own directory."""
        self.step("notes")
        if settled["notes"]:
            found = await self.read("notes", [settled["notes_file"]], where)
            if found.status != 0 or found.lines[:1] not in (("there",), ("absent",)):
                raise self.ssh_failed(found, where)
            kept = LIVE.search("\n".join(found.lines[1:]))
            values = self.notes_values(target, settled, plan, through, kept.group(0) if kept else "")
            await self.write("directory", [settled["notes_dir"], "0700"])
            await self.write("file", [settled["notes_file"], "0600"], notes_text(values).encode())
        self.step("notes", "done")

    def notes_values(
        self, target: fleet.Target, settled: Mapping[str, Any], plan: Mapping[str, Any], through: bool, live: str
    ) -> dict[str, object]:
        """vm_session.md.j2's values, by code.yml's names, for target: the program PRODUCT, the writes on this
        computer the engine's own list's (controller_writes.py, its rows built), the live section live."""
        vm: dict[str, object] = {"name": target.name, "node": target.node, "address": target.address}
        vm.update({"machine": True} if target.kind == fleet.MACHINE else {"vmid": target.vmid, "machine": False})
        vm.update({key: getattr(target, key) for key in ("maxcpu", "maxmem", "maxdisk") if getattr(target, key)})
        vm["key_alias"] = target.identity
        host_flag = f" --host {self.host.host_flag}" if self.host.host_flag else ""
        setting = str(self.settings.get("editor") or "")
        return {
            "code_program": PRODUCT,
            "claude_vm_names": [target.name],
            "claude_vm_addressed": [vm],
            "hostvars": {target.name: {"claude_vm_ssh_via": self.host.name if through else ""}},
            "claude_host_flag": host_flag,
            "claude_ssh_origin": self.host.name,
            "code_editor": self.key,
            "code_editor_name": self.editor_name,
            "code_editor_family": str(self.editor.get("family") or ""),
            "code_editor_tasks": bool(self.editor.get("window_tasks")),
            "code_editor_claude": str(self.editor.get("claude_terminal") or "none"),
            "code_editor_flag": ("" if self.key == setting else f" --editor {self.key}") + host_flag,
            "code_claude_task_there": bool(plan.get("claude_task")),
            "vm_user": target.user,
            "code_root": settled["root"],
            "code_target": settled["target"],
            "code_notes_dir": settled["notes_dir"],
            "code_notes_live": live,
            "code_remote_control_unit": remote_control.unit(self.settings),
            "claude_code_remote_control": self.settings.get("claude_code_remote_control") is not False,
            "github_auth": self.settings.get("github_auth") is not False,
            "github_app": self.settings.get("github_app") is True,
            "tailscale_wanted": self.settings.get("vpn") == "tailscale",
            "code_here_home": self.host.environ.get("HOME", ""),
            "claude_ssh_known_hosts_file": str(runner.KNOWN_HOSTS),
            **written_here(),
        }

    async def run(self) -> None:
        target = await self.find()
        route, rules, alias, where, home = await self.reach(target)
        await self.read_sessions(home)
        settled = await self.folder(home, where)
        await self.alias(route, rules, target, settled["root"])
        await self.read_repo(settled)
        plan = await self.editor_here(target, settled, where, route)
        await self.directory(settled, plan, where)
        await self.copy_sessions()
        await self.carry_repo()
        await self.notes(target, settled, plan, route.through, where)
        await self.window(settled, plan)


def vm_of(target: fleet.Target) -> dict[str, object]:
    """target as the editors' plan names it: its name and its VM ID. A listed machine has none: it is given PLAN_VMID,
    the least refs.VmRef's validation takes, which nothing of editors/ reads and the notes never get (card J12)."""
    return {"name": target.name, "vmid": target.vmid if target.kind != fleet.MACHINE else PLAN_VMID}


def written_here() -> dict[str, object]:
    """The notes' list of what is written on this computer, by code.yml's names: controller_writes.py's rows that are
    built, each its place, what, writer, when, what takes it out and one editor family's its family, and the lines
    beside."""
    fields = ("path", "what", "writer", "when", "removed_by")
    rows = [
        {**{field: getattr(row, field) for field in fields}, **({"editor": row.editor} if row.editor else {})}
        for row in controller_writes.ROWS
        if not row.card
    ]
    return {"code_controller_writes": rows, "code_controller_also": list(controller_writes.ALSO)}


def notes_text(values: Mapping[str, object]) -> str:
    """vm_session.md.j2 rendered with values as code.yml's lookup renders it, by jinja2 alone: Ansible's bool filter,
    its vars lookup reading values, and its undefined, which an attribute of extends and printing refuses."""
    import jinja2

    def lookup(kind: str, name: str, default: object = "") -> object:
        return values.get(name, default)

    def boolean(value: object) -> bool:
        return value if isinstance(value, bool) else str(value).strip().lower() in ("1", "on", "t", "true", "y", "yes")

    class Undefined(jinja2.ChainableUndefined, jinja2.StrictUndefined):
        pass

    environment = jinja2.Environment(trim_blocks=True, keep_trailing_newline=True, undefined=Undefined)
    environment.filters["bool"] = boolean
    return environment.from_string(NOTES_TEMPLATE.read_text(), globals={"lookup": lookup}).render(values)


async def window(
    ctx: Context,
    host: fleet.Host,
    asked: Asked,
    *,
    in_deploy: bool = False,
    route: routes.Route | None = None,
    made: Callable[[Context, fleet.Host, Asked, str, routes.Route | None], Opening] | None = None,
) -> bool:
    """asked's VM opened in the editor, its editor stage run, over route (settled where None), by made's run (Opening's,
    or a client's: control/client/code.py): True once the window opened. Failed for what stopped it, said by the
    stage's end; inside deploy (in_deploy) said instead with the line that opens it later, and False, the stage skipped
    and nothing else stopped."""
    try:
        opening = (made or Opening)(ctx, host, asked, before(asked, _values(host.values)), route)
    except Failed as failed:
        if not in_deploy:
            raise
        report.say(ctx, None, MATTER, failed.sentence, "")
        return False
    try:
        try:
            await opening.run()
        except (ProxmoxError, TransportError) as error:
            raise Failed(f"{host.name} could not be read: {fleet.sentence(error)}", refused=False) from None
        except OSError as error:
            if not in_deploy:
                raise
            raise Failed(f"{asked.name}: {one_line(str(error), None)}", refused=False) from None
    except Failed as failed:
        why = one_line(failed.sentence, None)
        if in_deploy:
            later = opening.start() if failed.matter == STOPPED_MATTER else opening.again()
            text = (
                said(
                    "{name} is stopped, and this deploy left it so: it was not configured, signed in or opened in"
                    " {editor}. To start it and finish the deploy: {line}",
                    {"name": asked.name, "editor": opening.editor_name, "line": later},
                )
                if failed.matter == STOPPED_MATTER
                else said(
                    "{why} {editor} was not opened; to open it later: {line}",
                    {"why": why, "editor": opening.editor_name, "line": later},
                )
            )
            if opening.step_open:
                opening.step(opening.step_open, "skipped")
            report.say(ctx, opening.machine, failed.matter, text,
                       printer.line(later.verb, later.values, refused=False, host_flag=later.host_flag))  # fmt: skip
            ctx.emit("stage", opening.machine, STAGE, outcome="skipped")
            return False
        opening.failed(why)
        raise
    ctx.emit("stage", opening.machine, STAGE, outcome="done")
    ctx.emit("end", opening.machine, "opened", outcome="succeeded")
    return True


def _refused(sentence: str) -> int:
    print(f"error: {one_line(sentence, None).removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


def started(asked: Asked, given: object) -> tuple[Asked, dict[str, str]]:
    """The starter a code run's job records (detached.starter where given detached it, else terminal), and asked
    marked an agent's where the agents' server started it, which the sync's select holds to (repository.py)."""
    from ..runs import detached

    starter = detached.starter() if getattr(given, "detached_run", False) is True else {"kind": "terminal"}
    return dataclasses.replace(asked, agent=starter["kind"] == "mcp"), starter


def run(given: Any, **values: object) -> int:
    """code's handler (words.py's row): the editor and the managed file refused before the run, then the window as its
    run, under the VM's lock. The exit status: 0 once the window opened, 1 for a
    refusal before anything was written, 2 for a failure after, 130 for a run a person cancelled."""
    environ = dict(os.environ)
    words = tuple(str(word) for word in getattr(given, "set", ()) or ())
    asked = Asked(str(values.get("name") or ""), str(values.get("project") or ""), str(values.get("editor") or ""),
                  str(values.get("session") or ""), values.get("take_over") is True,
                  claims.given({"set": list(words)}), getattr(given, "source", None))  # fmt: skip
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        layout = hosts.Layout(home, environ)
        machine = fleet.listed_refusal("code", values, fleet.listed(home, (asked.name,)))
        if machine is not None:
            return _refused(machine)
        spelled = fleet.listed_names(home, (asked.name,))
        listed = spelled[0] if spelled else None
        request = model.Request(host=str(values.get("host") or ""), names=(asked.name,))
        reached = None if listed else hosts.reach(layout, request)
        many = reached is not None and layout.many()
        for note in reached.notes if reached is not None else ():
            print(f"warning: {note.text}" if note.level == "warning" else note.text, file=sys.stderr)
        host_name = fleet.LISTED if reached is None else reached.host.name
        given_values = overrides.run_values(words, secrets=(), environ=environ)
        settings = overrides.resolve(home, host_name, given_values, machine=listed, environ=environ)
        before(asked, _values(settings))
    except (hosts.Refused, overrides.Refused, paths.Refused, fleet.Refused, ValueError) as error:
        return _refused(str(error))
    except Failed as failed:
        return _refused(failed.sentence)

    from .. import runs
    from ..runs import live, locks, textlog

    asked, starter = started(asked, given)
    verbosity = getattr(given, "verbosity", 0)
    host_flag = None if values.get("host") else host_name if many else ""
    title = printer.line("code", values, refused=True, host_flag=host_flag)

    async def body(ctx: Context) -> int:
        import asyncio

        view = live.Live(
            ctx.job,
            DECLARED,
            verbosity=verbosity if isinstance(verbosity, int) else 0,
            cancelled=ctx.cancelled,
            title=title,
            host=host_name if many else "",
        )
        try:
            if reached is None:
                host = await asyncio.to_thread(
                    fleet.open_machines, home, words, environ, aside=view.aside, machine=listed
                )
            else:
                host = await asyncio.to_thread(fleet.open_for_run, home, reached, words, environ, aside=view.aside)
        except (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused) as error:
            return _refused(fleet.sentence(error))
        with host:
            try:
                await window(ctx, host, asked)
            except Failed as failed:
                if ctx.cancelled.is_set():
                    return EXITS["cancelled"]
                return EXITS["refused"] if failed.refused else EXITS["failed"]
        return EXITS["done"]

    draft = runs.Draft(
        paths.jobs_dir(home),
        "code",
        title,
        host_name,
        [],
        starter,
        True,
        values=values,
        lock_machines=[(host_name, listed or asked.name)],
        lock_policy=locks.policy_of(str(settings["run_lock"].value)),
        logs=textlog.logs(home, given),
        ready=fleet.key_ready(home, settings, environ),
    )
    return runs.run(draft, body)
