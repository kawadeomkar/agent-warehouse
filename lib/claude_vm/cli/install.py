"""aw install's handler (cards H18, H14 and H15; §16.3), as a run under the fleet's lock.

In a checkout it runs the launcher's `install_env` as one child, the installed program's options refused (H18). For
the installed program, or a checkout's first install with `--from .`, `installed` brings the installed program to a
signed release and uv's newest patch of 3.14 (H14, H15), says what is newer (--newer) or goes back one (--rollback)."""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import shutil
import signal
import sys
import tempfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, TextIO
from urllib.parse import urlsplit

from claude_vm import account, text
from claude_vm.cli import started
from claude_vm.fleet import paths
from claude_vm.schema import patterns
from claude_vm.schema.printer import as_aw, line, said
from claude_vm.schema.words import EXITS, Line

if TYPE_CHECKING:
    from asyncio import StreamReader
    from asyncio.subprocess import Process

    from claude_vm.fleet.record import FleetRecord
    from claude_vm.runs.attached import Body, Context

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
SHELL = "/bin/sh"
INSTALL_ENV = "--install-env"
INSTALLED = {"version": "--version", "newer": "--newer", "rollback": "--rollback", "without": "--without"}
INSTALLED_CARDS = "cards H14 and H15"
ALONE = {"newer": "--newer", "rollback": "--rollback"}
NOT_WITH_FROM = {"version": "--version", "lock": "--lock", **ALONE}
CHUNK = 64 * 1024
RELEASE_FILE = "release.json"
SIGNERS = "release_signers"
CURRENT = paths.CURRENT
ENVIRONMENT = ".venv"
STAMP = "aw-synced"
GROUPS = "groups:"
MANAGED_PYTHON = "3.14"
OPTIONAL = "mcp"
LAUNCHER = (".local", "bin", "aw")
PINNED = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")
SSH_URLS = ("ssh://", "git+ssh://", "ssh+git://")
AGAIN = Line("install", {})
LS_REMOTE = ("git", "ls-remote", "--tags", "--refs")

IN_A_CHECKOUT = (
    "error: {flags} {are} the installed program's, after 3.0 ({cards}): a checkout gets a newer version with git pull,"
    " and then {line}"
)
NEITHER = (
    "error: {root} is neither a checkout of agent-warehouse (a justfile and a .git) nor an installed release"
    " (release.json): {line} has nothing to install"
)
TOGETHER = (
    "error: {flags} are not taken together: --newer only reads, and --rollback goes back to the newest release kept"
    " older than the one installed now"
)
LOCK_INSTALLED = (
    "error: --lock is a checkout's, which writes uv.lock after a pin is edited: the installed program fetches its"
    " releases with their own lock, with {line}"
)
FROM_INSTALLED = (
    "error: --from is a first install's, in the clone of a release's tag: the installed program fetches its releases"
    " itself, with {line}"
)
FROM_ELSEWHERE = (
    "error: --from names {tree}, which is not the tree of the aw that runs, {root}: a first install runs the clone's"
    " own aw, in that clone"
)
FROM_TAKES = "error: {flags} {are} not taken with --from, which installs the release its clone has checked out"
NO_RECORD = "error: {file} is not a release's record (its version and its repository): {why}"
NOT_A_LINK = "error: {current} is not a link, which install switches by a rename: move it aside, and run {line} again"
NO_SIGNERS = "error: {file}, the keys a release is checked against, cannot be read: {why}"
LINKED = "error: {folder} is a link, which install neither follows nor removes: move it aside, and run {line} again"
ANOTHER = "error: {folder} holds the record of another release, {version}: move it aside, and run {line} again"
RUNNING = (
    "error: {folder} is the tree of the program that runs, which install never fetches into: run {line} from the"
    " installed program, {launcher}"
)
BUSY = "error: another install holds {lock}, the lock of the installed program's releases: run {line} once it has ended"
OLDER = (
    "error: {current} names {running}, and {tree} is at {tag}, which is not newer: the installed program, {launcher},"
    " goes back to it with {line}"
)
OLDER_STILL = "error: {current} names {running}, and {tree} is at {tag}, which is not newer: nothing installed"
UNSYNCED = (
    "error: {environment}, the environment of the release installed now, is not whole: run {line} again once uv can"
    " sync it"
)
BEFORE_KEPT = "The release before, in {folder}, is kept: {line} goes back to it."
BEFORE_KEPT_STILL = "The release before, in {folder}, is kept."
BEFORE_KEPT_BY = (
    "The release before, in {folder}, is kept: the installed program, {launcher}, goes back to it with {line}."
)
CUT_SHORT = (
    "The Ctrl-C came after the switch, which stands, and so does whatever uv python upgrade {python} had done by then."
)
NOTHING_BEFORE = "error: {releases} keeps no whole release older than {named}: there is none to go back to"
RAISED = "error: this fleet keeps {kept}: going back to {tag} is refused, and {named} stays installed"
UNREAD = (
    "error: what {tag} reads of this fleet cannot be told ({why}): going back to it is refused, and {named} stays"
    " installed"
)
NEWER_RELEASE = "{tag} is newer than {running}, which runs: {line} installs it, its signature checked then."
NO_NEWER = "{running} runs, and {source} has no newer release."
PATCH_KNOWN = "Python {version}{built}; this uv knows {newest}{newest_built}: {line} upgrades it."
PATCH_NEWEST = "Python {version}{built}: the newest this uv knows; a newer uv may know a newer patch."
UPGRADED = "Python {python} is now {version}, by uv; the patch before stays, for the runs that use it."
ON_THE_NEWEST = "Python {python} is on the newest patch this uv knows."
UPGRADE_SAID = "uv python upgrade {python} said: {said}."
NOT_UPGRADED = "Python {python} is as it was: uv python upgrade {python} {ended} ({said}); the release is installed."
READS = (
    "import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom claude_vm.fleet import record\n"
    "print(json.dumps({'format': record.FORMAT, 'stores': dict(record.KNOWN)}))"
)
UNRECORDED = (
    "{line} writes no job of its own: this fleet keeps {kept}, so it holds the fleet's lock alone and keeps no log"
)
UNRECORDED_AWAY = (
    "error: this fleet keeps {kept}, so {line} writes no job of its own, and a detached run is followed by its job:"
    " run {line} at a terminal"
)
ON_PATH = "Wrote {path}, which runs the installed program: have {folder} on your PATH."
OFF_PATH = (
    "Wrote {path}, which runs the installed program: {folder} is not on your PATH, and nothing on macOS puts it there;"
    " for {shell}, your login shell, run {line} and open a new terminal."
)
EXPORT = """echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/{profile}"""
PROFILES = {"zsh": ".zprofile", "bash": ".bash_profile"}
WITH_USER = (
    "{tree}'s origin names a user or a password, which release.json would keep and a run's log would show: set it to"
    " the repository's address alone, and clone the tag again."
)


def _refused(sentence: str) -> int:
    print(sentence, file=sys.stderr)
    return EXITS["refused"]


def _given(values: Mapping[str, object], field: str) -> bool:
    """Whether field was typed: the dispatch hands only what was given, so an empty value (`--version=`) was."""
    return values.get(field) not in (None, False)


def _listed(flags: Sequence[str]) -> tuple[str, str, str]:
    one = len(flags) == 1
    return ", ".join(flags), "is" if one else "are", "it" if one else "them"


def _draft(run: Any, home: paths.Home, values: Mapping[str, object], away: bool) -> Any:
    from claude_vm import runs
    from claude_vm.runs import textlog

    return runs.Draft(
        paths.jobs_dir(home),
        "install",
        line("install", values, refused=True),
        None,
        [],
        {"kind": "detach" if away else "terminal"},
        True,
        values=values,
        logs=textlog.logs(home, run),
    )


def install(run: Any, **values: object) -> int:
    """install's handler (words.py's row): in a checkout without --from, refused before the run as the module says,
    then the launcher's install_env as its run, under the fleet's lock; else `installed`. The exit status."""
    again = Line("install", {})
    found = paths.kind(PROGRAM_ROOT)
    if found == "installed" or (found == "checkout" and _given(values, "from_")):
        return installed(run, found, **values)
    if found != "checkout":
        return _refused(said(NEITHER, {"root": PROGRAM_ROOT, "line": again}))
    flags = [typed for field, typed in INSTALLED.items() if _given(values, field)]
    if flags:
        are = "is" if len(flags) == 1 else "are"
        flagged = ", ".join(flags)
        return _refused(said(IN_A_CHECKOUT, {"flags": flagged, "are": are, "cards": INSTALLED_CARDS, "line": again}))
    environ = dict(os.environ)
    try:
        home = paths.home(PROGRAM_ROOT, environ)
    except paths.Refused as error:
        return _refused(f"error: {error}")

    lock = values.get("lock") is True
    away = getattr(run, "detached_run", False) is True
    argv = [SHELL, str(PROGRAM_ROOT / "aw"), INSTALL_ENV, *(["--lock"] if lock else [])]
    try:
        here = Path(started.here(environ))
    except started.Unread as unread:
        return _refused(started.said(unread))

    async def body(ctx: Context) -> int:
        if ctx.cancelled.is_set():
            return EXITS["cancelled"]
        status = await _relayed(ctx, argv, here, environ, away)
        if status is None:
            return EXITS["cancelled"]
        return EXITS["done"] if status == 0 else EXITS["failed"]

    return _ran(_draft(run, home, values, away), body, home, away)


def installed(run: Any, found: str, **values: object) -> int:
    """The installed program brought to a signed release, as a run under the fleet's lock and the releases' own: from
    the repository its release.json names (found "installed"), or from the clone the program runs in (found "checkout",
    --from). The release is checked against the release_signers of the program that runs, read first; a kept whole
    release is switched to, never fetched again; --newer is answered before any run, and --rollback goes back to the
    newest release kept older than the one installed. The exit status."""
    first = found == "checkout"
    newer, rollback = _given(values, "newer"), _given(values, "rollback")
    away = getattr(run, "detached_run", False) is True
    flags = [typed for field, typed in INSTALLED.items() if _given(values, field)]
    if away and newer:
        flags.append("--detach")
    if not first and (newer or rollback) and len(flags) > 1:
        return _refused(said(TOGETHER, {"flags": _listed(flags)[0]}))
    again = Line("install", {"from_": "."} if first else {})
    if not first and _given(values, "from_"):
        return _refused(said(FROM_INSTALLED, {"line": again}))
    if not first and _given(values, "lock"):
        return _refused(said(LOCK_INSTALLED, {"line": again}))
    if first:
        flags = [typed for field, typed in NOT_WITH_FROM.items() if _given(values, field)]
        if flags:
            listed, are, _ = _listed(flags)
            return _refused(said(FROM_TAKES, {"flags": listed, "are": are}))
        tree = Path(os.path.abspath(os.path.expanduser(str(values["from_"]) or ".")))
        if not (paths.inside(tree, PROGRAM_ROOT) and paths.inside(PROGRAM_ROOT, tree)):
            return _refused(said(FROM_ELSEWHERE, {"tree": tree, "root": PROGRAM_ROOT}))
    environ = dict(os.environ)
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        data = paths.installed(environ, PROGRAM_ROOT)[2]
        user = paths.user_home(environ)
    except paths.Refused as error:
        return _refused(f"error: {error}")
    current = data / CURRENT
    if (current.exists() or current.is_symlink()) and not current.is_symlink():
        return _refused(said(NOT_A_LINK, {"current": current, "line": again}))
    record: dict[str, object] = {}
    if not first:
        try:
            record = _record(PROGRAM_ROOT / RELEASE_FILE)
        except ValueError as error:
            return _refused(said(NO_RECORD, {"file": PROGRAM_ROOT / RELEASE_FILE, "why": error}))
    if newer:
        from claude_vm.cli.newer import answered

        return answered(str(record["repository"]), str(record["version"]), PROGRAM_ROOT, data, environ)
    try:
        signers = (PROGRAM_ROOT / SIGNERS).read_bytes()
    except OSError as error:
        return _refused(said(NO_SIGNERS, {"file": PROGRAM_ROOT / SIGNERS, "why": error.strerror or error}))
    wanted = str(values.get("version") or "")
    groups = [] if values.get("without") == OPTIONAL else ["--group", OPTIONAL]

    async def body(ctx: Context) -> int:
        step = _Steps(ctx, away, environ)
        status = await _chosen(step)
        if status != EXITS["done"] or rollback:
            return status
        return await step.upgraded(data)

    async def _chosen(step: _Steps) -> int:
        from claude_vm.cli import release
        from claude_vm.runs import locks

        releases = data / paths.RELEASES
        if first:
            chosen = await step.at_head(PROGRAM_ROOT)
            if chosen is None:
                return EXITS["failed"]
            tag, repository = chosen
            source = str(PROGRAM_ROOT)
            running = _named_by(current)
            if running is not None and running != tag and not _newer(tag, running):
                shown = {"current": current, "running": running, "tree": PROGRAM_ROOT, "tag": tag}
                back, launcher = as_aw(Line("install", {"version": tag})), _own_launcher(user, data)
                older = OLDER if launcher is not None else OLDER_STILL
                step.say(said(older, {**shown, "launcher": launcher, "line": back}), err=True)
                return EXITS["refused"]
        elif rollback:
            repository = source = str(record["repository"])
            base = _named_by(current) or str(record["version"])
            tag = older_kept(releases, base)
            if tag is None:
                step.say(said(NOTHING_BEFORE, {"releases": releases, "named": base}), err=True)
                return EXITS["refused"]
        else:
            repository = source = str(record["repository"])
            kept = _kept(releases, wanted) if wanted else None
            tag = kept or await step.tag_of(source, wanted)
            if tag is None:
                return EXITS["failed"]
            running = str(record["version"])
            if not wanted and not _newer(tag, running):
                named = _named_by(current)
                if named is None or await step.ready(current):
                    step.say(f"{running} runs, and {release.plain(source)} has no newer release: nothing to install.")
                    return EXITS["done"]
                tag = named
        try:
            releases.mkdir(parents=True, exist_ok=True)
            with locks.releases(releases) as taken:
                if not taken:
                    step.say(said(BUSY, {"lock": releases / locks.RELEASES_LOCK, "line": again}), err=True)
                    return EXITS["refused"]
                with tempfile.TemporaryDirectory(prefix="aw-signers-", ignore_cleanup_errors=True) as copy:
                    allowed = Path(copy) / SIGNERS
                    allowed.write_bytes(signers)
                    done = await _brought(step, tag, source, repository, allowed, releases, user, groups)
        except OSError as error:
            step.refuse(f"install stopped, nothing switched: {error}.")
            return EXITS["failed"]
        if isinstance(done, int):
            return done
        folder, kept_before, before, left = done
        with contextlib.suppress(OSError):
            step.say(f"aw is now {tag}, in {folder}{', kept from before: nothing fetched' if kept_before else ''}.")
            if before is not None and os.path.realpath(data / before) != os.path.realpath(folder):
                shown = {"folder": data / before, "launcher": _own_launcher(user, data) if first else None}
                if left is None or not patterns.full("release", left) or (first and shown["launcher"] is None):
                    step.say(said(BEFORE_KEPT_STILL, shown))
                else:
                    back = Line("install", {"version": left})
                    sentence, named = (BEFORE_KEPT_BY, as_aw(back)) if first else (BEFORE_KEPT, back)
                    step.say(said(sentence, {**shown, "line": named}))
            step.say(
                f"Nothing removes a release's folder yet: remove one you no longer need from {releases}"
                f" yourself, never the one {current} names."
            )
        return EXITS["done"]

    async def _brought(
        step: _Steps,
        tag: str,
        source: str,
        repository: str,
        allowed: Path,
        releases: Path,
        user: Path,
        groups: list[str],
    ) -> int | tuple[Path, bool, str | None, str | None]:
        folder = releases / tag
        if folder.is_symlink():
            step.say(said(LINKED, {"folder": folder, "line": again}), err=True)
            return EXITS["refused"]
        try:
            version: str | None = str(_record(folder / RELEASE_FILE)["version"])
        except ValueError:
            version = None
        kept = version is not None
        if kept:
            if version != tag:
                step.say(said(ANOTHER, {"folder": folder, "version": version, "line": again}), err=True)
                return EXITS["refused"]
            if current.is_symlink() and paths.inside(current, folder) and paths.inside(folder, current):
                return await _repaired(step, tag, folder, groups)
            status = await step.kept(folder, tag, allowed, groups)
        elif paths.inside(folder, PROGRAM_ROOT) or paths.inside(PROGRAM_ROOT, folder):
            launcher = user.joinpath(*LAUNCHER)
            step.say(said(RUNNING, {"folder": folder, "line": again, "launcher": launcher}), err=True)
            return EXITS["refused"]
        else:
            status = await _fetched_whole(step, tag, source, repository, allowed, folder, groups)
        if step.ctx.cancelled.is_set():
            return EXITS["cancelled"]
        if status is not None:
            return status
        named = _named_by(current)
        running = named or (str(record["version"]) if record else None)
        if running is not None and _newer(running, tag):
            status = await step.formats(folder, tag, running, home)
            if status is not None:
                return status
        before = os.readlink(current) if current.is_symlink() else None
        if step.ctx.cancelled.is_set():
            return EXITS["cancelled"]
        step.launcher(user, data)
        _switched(data, tag)
        step.switched()
        return folder, kept, before, named

    async def _repaired(step: _Steps, tag: str, folder: Path, groups: list[str]) -> int:
        held = synced_groups(folder)
        if await step.ready(folder) and (not wanted or held == groups[1::2]):
            step.say(f"{tag} is the release installed now, in {folder}: nothing to install.")
            return EXITS["done"]
        status = await step.synced(folder, groups)
        if status is not None:
            environment = Path(os.path.realpath(folder)) / ENVIRONMENT
            step.say(said(UNSYNCED, {"environment": environment, "line": again}), err=True)
            return status
        moved = held is not None and held != groups[1::2]
        changed = f", {'with' if groups else 'without'} the group {OPTIONAL}" if moved else ""
        step.say(f"{tag} is the release installed now, in {folder}: its environment is synced again{changed}.")
        return EXITS["done"]

    return _ran(_draft(run, home, values, away), body, home, away)


def _unrecorded(home: paths.Home) -> str | None:
    """What fleet.json keeps other than this program writes of the jobs, the store a run's job goes in: its jobs in
    another format, lower or higher, or fleet.json itself newer; None where it keeps neither, there is none, or it
    cannot be read (§16.9)."""
    from claude_vm.fleet import record

    try:
        found = record.read(home)
    except record.Newer:
        return f"its record ({record.FILE}) in a format newer than this program reads"
    except record.Refused:
        return None
    if found is None or found.stores["jobs"] == record.KNOWN["jobs"]:
        return None
    return f"its jobs in format {found.stores['jobs']}, where this program writes {record.KNOWN['jobs']}"


def _ran(draft: Any, body: Body, home: paths.Home, away: bool) -> int:
    """draft's run (runs.run); where the fleet's jobs are in another format than this program writes (_unrecorded),
    its body under the fleet's lock alone (locks.exclusive), said in one line, its job in a folder of its own outside
    the fleet, which the run removes at its end (runs.Draft's own_dir), and no log; a detached one refused, since a
    detached run is followed by its job (§16.9)."""
    from claude_vm import runs

    kept = _unrecorded(home)
    if kept is None:
        return runs.run(draft, body)
    if away:
        return _refused(said(UNRECORDED_AWAY, {"kept": kept, "line": Line("install", dict(draft.values))}))
    print(said(UNRECORDED, {"kept": kept, "line": AGAIN}), file=sys.stderr)
    from dataclasses import replace

    from claude_vm.runs import locks

    own = Path(tempfile.mkdtemp(prefix="aw-install-"))
    try:
        with locks.exclusive(paths.state(home), draft.command):
            return runs.run(replace(draft, jobs_dir=own / paths.JOBS, logs=None, own_dir=own), body)
    finally:
        shutil.rmtree(own, ignore_errors=True)


def _record(path: Path) -> dict[str, object]:
    """The running release's release.json: its version and its repository, each a string. ValueError where not."""
    try:
        record = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(str(error)) from None
    if not isinstance(record, dict) or not all(isinstance(record.get(key), str) for key in ("version", "repository")):
        raise ValueError("it names no version and repository")
    return record


def _numbers(tag: str) -> tuple[int, ...]:
    return tuple(int(part) for part in tag.removeprefix("v").split("-", 1)[0].split("."))


def _order(tag: str) -> tuple[tuple[int, ...], int, tuple[tuple[int, int | str], ...]]:
    """tag's place among releases, as semver orders them: its numbers, then a final release after its prereleases,
    and prereleases by their identifiers, numbers by value and before words. ValueError where it has no numbers."""
    pre = tag.partition("-")[2]
    named = tuple((0, int(each)) if each.isdigit() else (1, each) for each in pre.split(".")) if pre else ()
    return _numbers(tag), 0 if pre else 1, named


def _newer(tag: str, running: str) -> bool:
    """Whether tag is a release newer than running's version, by `_order`; True where running's is no release's."""
    try:
        return _order(tag) > _order(running)
    except ValueError:
        return True


def _named_by(current: Path) -> str | None:
    """The version of the release the link current names; None where it names none whole."""
    if not current.is_symlink():
        return None
    try:
        return str(_record(current / RELEASE_FILE)["version"])
    except ValueError:
        return None


def _kept(releases: Path, wanted: str) -> str | None:
    """The tag of a whole release kept in releases that names the release wanted, with or without its v."""
    for each in (wanted, wanted.removeprefix("v") if wanted.startswith("v") else f"v{wanted}"):
        folder = releases / each
        with contextlib.suppress(ValueError):
            if not folder.is_symlink() and _record(folder / RELEASE_FILE)["version"] == each:
                return each
    return None


def release_line(tags: Sequence[str], running: str, source: str) -> str:
    """--newer's line of the release: the newest release among tags, source's, where it is newer than running, else
    that source has none."""
    from claude_vm.cli import release

    tag = newest(tags)
    if tag is not None and _newer(tag, running):
        return said(NEWER_RELEASE, {"tag": tag, "running": running, "line": AGAIN})
    return said(NO_NEWER, {"running": running, "source": release.plain(source)})


def older_kept(releases: Path, named: str) -> str | None:
    """The tag of the newest whole release kept in releases that is older than the release named, by `_order`; None
    where none is."""
    found = []
    with contextlib.suppress(OSError):
        for folder in releases.iterdir():
            if folder.is_symlink() or not patterns.full("release", folder.name) or not _newer(named, folder.name):
                continue
            with contextlib.suppress(ValueError):
                if _record(folder / RELEASE_FILE)["version"] == folder.name:
                    found.append(folder.name)
    return max(found, key=_order, default=None)


def raised(kept: FleetRecord, reads: object, tag: str) -> str | None:
    """Each number of the fleet's record kept above what release tag reads (reads, its answer to READS), said as a
    list; None where it reads them all, a store it has no number for being none it reads. ValueError where reads is
    no such answer."""
    stores = reads.get("stores") if isinstance(reads, dict) else None
    if not isinstance(reads, dict) or not _number(reads.get("format")) or not isinstance(stores, dict):
        raise ValueError("its answer names no format of fleet.json and of its stores")
    if not all(isinstance(name, str) and _number(most) for name, most in stores.items()):
        raise ValueError("its answer names a store with no format number")
    found = [(f"its record (fleet.json) in format {kept.format}", reads["format"])]
    found = found if kept.format > reads["format"] else []
    for name, number in kept.stores.items():
        if name in stores and number > stores[name]:
            found.append((f"its {name} in format {number}", stores[name]))
    if not found:
        return None
    each = [f"{what}, where {tag} reads {most} at most" for what, most in found]
    return each[0] if len(each) == 1 else ", ".join(each[:-1]) + " and " + each[-1]


def _number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def interpreter_line(found: str, listed: str, cwd: Path) -> str:
    """--newer's line of the interpreter: the entry of uv python list's JSON (listed) whose path is the interpreter
    uv python find names (found), paths read from cwd, its version and build; and the newest patch of 3.14 it lists.
    ValueError where they do not agree."""
    try:
        entries = json.loads(listed)
    except ValueError:
        entries = None
    if not isinstance(entries, list):
        raise ValueError(f"uv python list {MANAGED_PYTHON} answered no list of interpreters") from None
    patches = [(number, each) for each in entries if isinstance(each, dict) and (number := _patch(each)) is not None]
    target = os.path.realpath(cwd / found)
    mine = [(number, each) for number, each in patches if _resolved(cwd, each.get("path")) == target]
    if not found or not mine:
        shown = text.one_line(found or "nothing", 200)
        listing = f"uv python list {MANAGED_PYTHON}"
        raise ValueError(f"uv python find {MANAGED_PYTHON} names {shown}, which is none of those {listing} lists")
    number, entry = mine[0]
    known_number, known = max(patches, key=lambda pair: pair[0])
    filled = {"version": entry["version"], "built": _built_on(_built(Path(target)))}
    if known_number <= number:
        return said(PATCH_NEWEST, filled)
    built = _built(Path(_resolved(cwd, known.get("path")) or "")) or _built_by(known.get("url"))
    return said(PATCH_KNOWN, {**filled, "newest": known["version"], "newest_built": _built_on(built), "line": AGAIN})


def _patch(entry: dict[str, Any]) -> int | None:
    """entry's patch of CPython 3.14, from its version; None where it is another interpreter, or a prerelease."""
    version = entry.get("version")
    if entry.get("implementation", "cpython") != "cpython" or entry.get("variant", "default") != "default":
        return None
    minor, _, patch = version.rpartition(".") if isinstance(version, str) else ("", "", "")
    return int(patch) if minor == MANAGED_PYTHON and patch.isascii() and patch.isdigit() and len(patch) < 5 else None


def _resolved(cwd: Path, path: object) -> str | None:
    return os.path.realpath(cwd / path) if isinstance(path, str) and path else None


def _built(python: Path) -> str | None:
    """The build tag, YYYYMMDD, in the first line of BUILD in the install folder of the interpreter python; None where
    there is none."""
    try:
        with open(python.parents[1] / "BUILD", encoding="ascii") as stream:
            tag = stream.readline(64).strip()
    except (OSError, ValueError, IndexError):
        return None
    return tag if len(tag) == 8 and tag.isdigit() else None


def _built_by(url: object) -> str | None:
    """The build tag in the path of a download's URL, the folder of its release; None where it has none."""
    parts = urlsplit(url).path.split("/") if isinstance(url, str) else []
    return next((part for part in parts if len(part) == 8 and part.isascii() and part.isdigit()), None)


def _built_on(tag: str | None) -> str:
    return f", built {tag[:4]}-{tag[4:6]}-{tag[6:]}" if tag else ""


def upgrade_said(status: int | None, heard: str) -> tuple[bool, str]:
    """Step 6's sentence from uv python upgrade's exit status (None where it did not start) and what it said, and
    whether it is said as a fault: a patch installed, the newest already there, or Python 3.14 as it was."""
    shown = text.one_line(heard.strip(), 600)
    if status == 0:
        for uttered in heard.splitlines():
            words = uttered.split()
            if words[:2] == ["Installed", "Python"] and len(words) > 2:
                return False, said(UPGRADED, {"python": MANAGED_PYTHON, "version": text.one_line(words[2], 40)})
        if "already on the latest supported patch release" in heard:
            return False, said(ON_THE_NEWEST, {"python": MANAGED_PYTHON})
        return False, said(UPGRADE_SAID, {"python": MANAGED_PYTHON, "said": shown or "nothing"})
    ended = "did not start" if status is None else f"ended with exit {status}"
    return True, said(NOT_UPGRADED, {"python": MANAGED_PYTHON, "ended": ended, "said": shown or "nothing more"})


def tags_listed(listed: str) -> list[str]:
    """The tags git ls-remote --tags --refs listed, each by its name."""
    return [each.split("\t", 1)[1].removeprefix("refs/tags/") for each in listed.splitlines() if "\t" in each]


def newest(tags: Sequence[str]) -> str | None:
    """The newest release among tags, those the `release` pattern holds and with no prerelease; None where none."""
    released = [tag for tag in tags if tag and patterns.full("release", tag) and "-" not in tag]
    return max(released, key=lambda tag: (_numbers(tag), tag), default=None)


def named(tags: Sequence[str], wanted: str) -> str | None:
    """The tag among tags that names the release wanted, with or without its v; None where none does."""
    spellings = [wanted, wanted.removeprefix("v") if wanted.startswith("v") else f"v{wanted}"]
    return next((each for each in spellings if each in tags), None)


def _with_user(origin: str) -> bool:
    """Whether origin, a URL, names a user or a password: an SSH address's user alone, which is no secret, is not."""
    if "://" not in origin:
        return False
    try:
        parts = urlsplit(origin)
        user, password = parts.username, parts.password
    except ValueError:
        return True
    return password is not None or (user is not None and not origin.lower().startswith(SSH_URLS))


def not_a_commit(tag: str) -> Callable[[str], bool]:
    """Whether a line is git's warning that tag, an annotated tag, is not a commit, which git clone --branch says of
    every release (X47's finding 4): nothing a person acts on."""
    start, end = f"warning: refs/tags/{tag} ", " is not a commit!"
    return lambda said: said.startswith(start) and said.endswith(end) and len(said) > len(start) + len(end)


def path_said(path: Path, environ: Mapping[str, str]) -> str:
    """The sentence after the launcher is written at path: on macOS, where its folder is not on environ's PATH, the
    line that puts it there for the account's login shell, zsh's or bash's, as the account database names it; else
    ON_PATH. Said, never done: no shell's file is read or written (§16.3)."""
    folder = path.parent
    on_path = {os.path.realpath(each) for each in environ.get("PATH", "").split(os.pathsep) if os.path.isabs(each)}
    shell = os.path.basename(account.login_shell())
    if sys.platform != "darwin" or os.path.realpath(folder) in on_path or shell not in PROFILES:
        return ON_PATH.format(path=path, folder=folder)
    return OFF_PATH.format(path=path, folder=folder, shell=shell, line=EXPORT.format(profile=PROFILES[shell]))


def synced_groups(folder: Path) -> list[str] | None:
    """The optional groups folder's environment was synced with, as its STAMP's GROUPS line records them after the
    tag; None, unknown, where it has no readable stamp or one without that line, as a program before H48 wrote it."""
    try:
        lines = (Path(os.path.realpath(folder)) / ENVIRONMENT / STAMP).read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    return lines[1].removeprefix(GROUPS).split() if len(lines) == 2 and lines[1].startswith(GROUPS) else None


def _removed(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
    else:
        shutil.rmtree(path)


async def _fetched_whole(
    step: _Steps, tag: str, source: str, repository: str, allowed: Path, folder: Path, groups: list[str]
) -> int | None:
    """folder, releases/<tag>, made whole: the tag cloned and checked against the signers file allowed in a staging
    folder beside it, renamed into place, its environment synced there by its real path, its release.json written
    last. None where it is; else the status, nothing of it left. Each leftover (no readable release.json) goes first."""
    releases = folder.parent
    for left in [*releases.glob(f".{tag}.*"), folder]:
        if left.exists() or left.is_symlink():
            _removed(left)
    staging = releases / f".{tag}.{os.getpid()}"
    status = await step.fetched(source, tag, staging, allowed)
    if status is not None:
        with contextlib.suppress(OSError):
            _removed(staging)
        return status
    os.rename(staging, folder)
    status = await step.synced(folder, groups)
    if status is not None:
        with contextlib.suppress(OSError):
            _removed(folder)
        return status
    written = folder / f".{RELEASE_FILE}.{os.getpid()}"
    written.write_text(json.dumps({"version": tag, "repository": repository}, indent=2) + "\n")
    os.replace(written, folder / RELEASE_FILE)
    return None


def _switched(data: Path, tag: str) -> None:
    """The link `current` in data names releases/<tag>, by one rename of a link made beside it."""
    staged = data / f".{CURRENT}.{os.getpid()}"
    with contextlib.suppress(FileNotFoundError):
        staged.unlink()
    os.symlink(os.path.join(paths.RELEASES, tag), staged)
    os.replace(staged, data / CURRENT)


def launcher_text(data: Path) -> str:
    """The installed program's launcher: the link `current` resolved once to its release's real path, and that
    release's interpreter on its tools/aw, isolated, so that a run keeps its release when `current` is switched."""
    named = shlex.quote(str(data / CURRENT))
    return (
        f"#!/bin/sh\nrelease=$(cd -P -- {named} && pwd -P) || exit 1\n"
        f'exec "$release/{ENVIRONMENT}/bin/python" -I "$release/tools/aw" "$@"\n'
    )


def _at_launcher(user: Path) -> str | None:
    """What ~/.local/bin/aw holds: None where nothing is there, and nothing where it cannot be read as text."""
    path = user.joinpath(*LAUNCHER)
    try:
        return path.read_text() if path.exists() or path.is_symlink() else None
    except (OSError, UnicodeDecodeError):
        return ""


def _own_launcher(user: Path, data: Path) -> Path | None:
    """~/.local/bin/aw where it is the launcher of the program installed in data; None where it is not."""
    return user.joinpath(*LAUNCHER) if _at_launcher(user) == launcher_text(data) else None


class _Steps:
    """The steps of a release's install, each a child of ctx's run or a write, each saying what it did."""

    def __init__(self, ctx: Context, away: bool, environ: Mapping[str, str]) -> None:
        self.ctx, self.away, self.environ = ctx, away, environ
        self.stands = False

    def switched(self) -> None:
        """The release is switched to: the run's work is done (Context.done), whatever cuts step 6 short."""
        self.stands = True
        self.ctx.done(EXITS["done"])

    def say(self, text: str, err: bool = False) -> None:
        _said(self.ctx, text.encode(), None if self.away else (sys.stderr if err else sys.stdout))

    def refuse(self, text: str) -> None:
        self.say(f"error: {text}", err=True)

    async def read(self, argv: list[str], cwd: Path, step: str) -> str | None:
        """argv's standard output, run in cwd with the release's cleaned environment; None, said, where it failed."""
        from claude_vm.cli import release

        done = await release.captured(self.ctx.job, argv, str(cwd), self.environ, step)
        if isinstance(done, str):
            self.refuse(done)
            return None
        status, out, err = done
        if status != 0:
            self.refuse(release.refusal(f"{step} said", status, err))
            return None
        return out.decode(errors="replace")

    async def at_head(self, tree: Path) -> tuple[str, str] | None:
        """The release tag tree's HEAD is at, and the repository tree was cloned from; None, said, where not one."""
        from claude_vm.cli import release

        origin = await self.read(["git", "config", "--get", "remote.origin.url"], tree, f"{tree}'s origin: git config")
        tags = await self.read(["git", "tag", "--points-at", "HEAD"], tree, f"{tree}'s tags: git tag")
        if origin is None or tags is None:
            return None
        found = [each for each in tags.split() if patterns.full("release", each)]
        stable = [each for each in found if "-" not in each]
        tag = found[0] if len(found) == 1 else stable[0] if len(stable) == 1 else None
        if tag is None:
            plain = release.plain(", ".join(found) or "none")
            self.refuse(f"{tree} has not checked out one release's tag (it is at {plain}): clone the tag itself.")
            return None
        if len(found) > 1:
            self.say(f"{tree} is at {release.plain(', '.join(found))}: the release installed is {tag}, the final one.")
        if _with_user(origin.strip()):
            self.refuse(WITH_USER.format(tree=tree))
            return None
        return tag, origin.strip()

    async def tags(self, source: str) -> list[str] | None:
        """The tags source lists, by git ls-remote; None, said, where it could not be read."""
        argv = list(LS_REMOTE) + ["--", source]
        listed = await self.read(argv, PROGRAM_ROOT, f"The releases of {source}: git ls-remote")
        return None if listed is None else tags_listed(listed)

    async def tag_of(self, source: str, wanted: str) -> str | None:
        """The tag of source's newest release, or of the one wanted; None, said, where there is none."""
        from claude_vm.cli import release

        tags = await self.tags(source)
        if tags is None:
            return None
        tag = named(tags, wanted) if wanted else newest(tags)
        if tag is None:
            which = f"release {wanted}" if wanted else "release"
            self.refuse(f"{release.plain(source)} has no {which} among its tags.")
        return tag

    async def fetched(self, source: str, tag: str, folder: Path, signers: Path) -> int | None:
        """The tag cloned from source into folder, a new folder, with no hook run and nothing checked out; checked
        against signers, and only then checked out. None where it is, else the status."""
        from claude_vm.cli import release

        argv = ["git", *PINNED, "clone", "--quiet", "--no-local", "--no-checkout", "--depth", "1", "--branch", tag]
        argv += ["--"]
        argv += [source, str(folder)]
        cleaned = release.cleaned(self.environ)
        status = await _relayed(self.ctx, argv, folder.parent, cleaned, self.away, dropped=not_a_commit(tag))
        if status is None:
            return EXITS["cancelled"]
        plain = release.plain(source)
        if status != 0:
            self.refuse(f"git clone of {tag} from {plain} ended with exit {status}.")
            return EXITS["failed"]
        where = f"the clone of {tag} from {plain}"
        moved = f"The clone of {tag} from {plain} is not at the tag {tag}, which git clone was asked for."
        head = await self.checked(folder, tag, signers, moved, where, plain)
        if head is None:
            return EXITS["failed"]
        argv = ["git", *PINNED, "checkout", "--quiet", "--force", "--detach", head]
        checkout = await self.read(argv, folder, f"The tree of {where}: git checkout")
        return None if checkout is not None else EXITS["failed"]

    async def checked(
        self, folder: Path, tag: str, signers: Path, moved: str, where: str | None = None, named: str | None = None
    ) -> str | None:
        """The commit of folder's HEAD, where it is the tag's and the tag passes the check against signers, by folder's
        own .git alone; None, said (moved where HEAD is another commit), where not. Each sentence names folder as where
        says (the tag's tree as named), and the signers as the release_signers of the program that runs."""
        from claude_vm.cli import release

        shown = where or str(folder)
        head = await self.read(["git", "rev-parse", "--verify", "HEAD"], folder, f"The HEAD of {shown}: git rev-parse")
        tagged = await self.read(
            ["git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"], folder, f"The tag {tag}: git rev-parse"
        )
        if head is None or tagged is None:
            return None
        if head.strip() != tagged.strip():
            self.refuse(moved)
            return None
        own = str(PROGRAM_ROOT / SIGNERS)
        refused = await release.verify(
            self.ctx.job, str(folder), tag, str(signers), self.environ, tree_named=named, signers_named=own
        )
        if refused is not None:
            self.refuse(refused)
            return None
        return head.strip()

    async def kept(self, folder: Path, tag: str, signers: Path, groups: list[str]) -> int | None:
        """A kept release made ready to switch to, folder left as it was where it is not: its tag checked against
        signers by its own .git, its tracked files as the tag has them, and its environment `ready`, synced again
        where it is not. None, else the status."""
        from claude_vm.cli import release

        moved = f"{folder} is not at its tag {tag}."
        if await self.checked(folder, tag, signers, moved) is None:
            self.say(f"{folder} is kept as it is, and nothing is switched.")
            return EXITS["refused"]
        argv = ["git", *PINNED, "status", "--porcelain", "--untracked-files=no"]
        changed = await self.read(argv, folder, f"{folder}'s files: git status")
        if changed is None or changed.strip():
            if changed:
                self.refuse(f"{folder} has files changed from its tag {tag}: {release.plain(changed)}")
            self.say(f"{folder} is kept as it is, and nothing is switched.")
            return EXITS["refused"]
        environment = Path(os.path.realpath(folder)) / ENVIRONMENT
        held = synced_groups(folder)
        if not await self.ready(folder):
            self.say(f"{environment} is not a whole environment: it is synced again.")
        elif held is None:
            self.say(f"{environment} is synced again: its stamp does not say its groups.")
        elif held != groups[1::2]:
            self.say(f"{environment} is synced again, {'with' if groups else 'without'} the group {OPTIONAL}.")
        else:
            return None
        return await self.synced(folder, groups)

    async def ready(self, folder: Path) -> bool:
        """Whether folder's environment is whole: the STAMP a finished sync writes is there, and its Python runs."""
        from claude_vm.cli import release

        real = Path(os.path.realpath(folder))
        if not (real / ENVIRONMENT / STAMP).is_file():
            return False
        argv = [str(real / ENVIRONMENT / "bin" / "python"), "-I", "-c", "pass"]
        ran = await release.captured(self.ctx.job, argv, str(real), self.environ, f"{real}'s environment")
        return isinstance(ran, tuple) and ran[0] == 0

    async def synced(self, folder: Path, groups: list[str]) -> int | None:
        """The release's own environment, synced from its lock by its real path with its bytecode, and the release's
        lib/claude_vm compiled by its own Python, given the text of the running program's tools/bytecode.py; its STAMP
        taken away first and written once both have finished. None where it is, else the status."""
        from claude_vm.cli import release

        real = Path(os.path.realpath(folder))
        stamp = real / ENVIRONMENT / STAMP
        stamp.unlink(missing_ok=True)
        env = {
            **release.cleaned(self.environ),
            "UV_COMPILE_BYTECODE": "1",
            "UV_PROJECT_ENVIRONMENT": str(real / ENVIRONMENT),
            "UV_PYTHON_DOWNLOADS": "automatic",
        }
        argv = ["uv", "sync", "--locked", "--managed-python", "--python", MANAGED_PYTHON, "--no-default-groups"]
        argv += [*groups, "--project", str(real)]
        status = await _relayed(self.ctx, argv, real, env, self.away)
        if status is None:
            return EXITS["cancelled"]
        if status != 0:
            self.refuse(f"uv sync of {real} ended with exit {status}.")
            return EXITS["failed"]
        compiles = (PROGRAM_ROOT / "tools" / "bytecode.py").read_text(encoding="utf-8")
        argv = [str(real / ENVIRONMENT / "bin" / "python"), "-I", "-c", compiles, str(real / "lib" / "claude_vm")]
        status = await _relayed(self.ctx, argv, real, release.cleaned(self.environ), self.away)
        if status is None:
            return EXITS["cancelled"]
        if status != 0:
            self.refuse(f"{real}'s bytecode was not written: its Python ended with exit {status}.")
            return EXITS["failed"]
        stamp.write_text(f"{folder.name}\n{' '.join([GROUPS, *groups[1::2]])}\n")
        return None

    async def formats(self, folder: Path, tag: str, named: str, home: paths.Home) -> int | None:
        """Going back to folder's release, tag, from the release named: refused, said, where the fleet's record keeps a
        format tag does not read, as its own Python answers READS; None where it reads them all, or none is kept."""
        from claude_vm.fleet import record

        filled = {"tag": tag, "named": named}
        try:
            kept = record.read(home)
        except (record.Refused, OSError) as error:
            self.say(said(UNREAD, {**filled, "why": str(error).removeprefix("error: ")}), err=True)
            return EXITS["refused"]
        if kept is None:
            return None
        real = Path(os.path.realpath(folder))
        argv = [str(real / ENVIRONMENT / "bin" / "python"), "-I", "-c", READS, str(real / "lib")]
        answer = await self.read(argv, real, f"What {tag} reads: its Python")
        try:
            if answer is None:
                raise ValueError("its Python did not answer")
            found = raised(kept, json.loads(answer), tag)
        except ValueError as error:
            self.say(said(UNREAD, {**filled, "why": error}), err=True)
            return EXITS["refused"]
        if found is not None:
            self.say(said(RAISED, {**filled, "kept": found}), err=True)
            return EXITS["refused"]
        return None

    async def upgraded(self, cwd: Path) -> int:
        """Step 6: uv's newest patch of CPython 3.14 that it knows, asked for in cwd once the release is installed, its
        words kept as the run's events, and what changed said in one sentence, or, where a Ctrl-C cut it short, that a
        switch made stands; uv's refusal, or a sentence that cannot be printed, fails no install. Done, or cancelled."""
        from claude_vm.cli import release

        heard: list[str] = []
        argv = ["uv", "python", "upgrade", MANAGED_PYTHON]
        try:
            status = await _relayed(self.ctx, argv, cwd, release.cleaned(self.environ), True, heard)
        except OSError as error:
            status, heard = -1, [error.strerror or str(error)]
        if status is None:
            if self.stands:
                with contextlib.suppress(OSError):
                    self.say(CUT_SHORT.format(python=MANAGED_PYTHON))
            return EXITS["cancelled"]
        fault, sentence = upgrade_said(None if status == -1 else status, "\n".join(heard))
        with contextlib.suppress(OSError):
            self.say(sentence, err=fault)
        return EXITS["done"]

    def launcher(self, user: Path, data: Path) -> None:
        """The launcher written to ~/.local/bin/aw, where none is or it is this one; said where another is left."""
        path = user.joinpath(*LAUNCHER)
        text = launcher_text(data)
        there = _at_launcher(user)
        if there == text:
            return
        if there is not None:
            self.say(f"{path} is not the installed program's launcher, so it is left as it is: it would run {data}.")
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(f".{path.name}.{os.getpid()}")
        staged.write_text(text)
        staged.chmod(0o755)
        os.replace(staged, path)
        self.say(path_said(path, self.environ))


async def _relayed(
    ctx: Context,
    argv: list[str],
    cwd: Path,
    env: Mapping[str, str],
    away: bool,
    heard: list[str] | None = None,
    dropped: Callable[[str], bool] | None = None,
) -> int | None:
    """argv run in cwd with env as a child of ctx's run, in a group of its own, each line it says an event of the run,
    said on its stream where the run is attached and kept in heard where given, but a line dropped takes; at the run's
    cancel its group is sent SIGINT (§16.3). Its exit status, None where the run was cancelled."""
    import asyncio

    from claude_vm.runs import children

    if ctx.cancelled.is_set():
        return None
    process = await children.start(
        ctx.job,
        argv,
        children.GROUP,
        env,
        asyncio.subprocess.DEVNULL,
        asyncio.subprocess.PIPE,
        asyncio.subprocess.PIPE,
        children.PROGRAM,
        cwd=str(cwd),
    )
    assert process.stdout is not None and process.stderr is not None
    out = None if away else sys.stdout
    err = None if away else sys.stderr
    relayed = asyncio.gather(
        _relay(ctx, process.stdout, out, heard, dropped), _relay(ctx, process.stderr, err, heard, dropped)
    )
    ended = asyncio.ensure_future(_ended(process, relayed))
    stopped = asyncio.ensure_future(ctx.cancelled.wait())
    try:
        await asyncio.wait((ended, stopped), return_when=asyncio.FIRST_COMPLETED)
        if not ended.done():
            # §16.3
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGINT)
        status = await ended
    finally:
        stopped.cancel()
    return None if ctx.cancelled.is_set() else status


async def _ended(process: Process, relayed: Awaitable[object]) -> int:
    """The child's exit status, once both its streams are said to their end."""
    await relayed
    return await process.wait()


async def _relay(
    ctx: Context,
    stream: StreamReader,
    shown: TextIO | None,
    heard: list[str] | None = None,
    dropped: Callable[[str], bool] | None = None,
) -> None:
    """Each line stream gives, to its end: an event of the run, said on shown where there is one, kept in heard; none
    of it where dropped takes the line."""
    kept = b""
    while True:
        read = await stream.read(CHUNK)
        if not read:
            break
        kept += read
        *lines, kept = kept.split(b"\n")
        for each in lines:
            if dropped is None or not dropped(each.decode("utf-8", "replace").rstrip("\r")):
                _said(ctx, each, shown, heard)
        while len(kept) >= CHUNK:
            _said(ctx, kept[:CHUNK], shown, heard)
            kept = kept[CHUNK:]
    if kept:
        _said(ctx, kept, shown, heard)


def _said(ctx: Context, raw: bytes, shown: TextIO | None, heard: list[str] | None = None) -> None:
    decoded = raw.decode("utf-8", "replace").rstrip("\r")
    ctx.emit("report", None, decoded)
    if shown is not None:
        with contextlib.suppress(BrokenPipeError):
            print(decoded, file=shown, flush=True)
    if heard is not None:
        heard.append(decoded)
