"""Where a fleet's files and its state are, for the program that is running (docs/architecture/engine/9-fleet.md §16.9).

One home holds the fleet: `client.yml`, which is one computer's own and never travels; `fleet/`, what a person copies
to a second computer (`hosts/<name>/`, `settings.yml`, `machines.yml`, `vault.age`, `fleet.json`); and, but for the
installed program, the state folder `state/` and the key file `vault-key`. The home is `AGENT_WAREHOUSE_HOME` where it
is set; else a checkout's own `.aw/`, inside that checkout, so that a new worktree has no fleet and changes nothing
until `init` runs there; else, for an installed release, `${XDG_CONFIG_HOME:-~/.config}/agent-warehouse/`, whose state
folder is `${XDG_STATE_HOME:-~/.local/state}/agent-warehouse/` and whose key file is in the data folder,
`${XDG_DATA_HOME:-~/.local/share}/agent-warehouse/vault-key`. A line `fleet_home: <path>` in the default home's
`client.yml` points a checkout at the installed program's home, or the reverse, once and never through a second one; a
home's own folder named there is none. It is read from its one line (`pointer_in`), and what YAML would read as a
pointer that line does not say is refused, so that the overrides' reader of `client.yml` (fleet/overrides.py) never
reads a home this module did not.

The state folder and the key file are derived from the home, whichever way it was reached and however its path is
spelled (a home is the installed program's by its identity on the file system, links read and case as the disk takes
it: `inside`), so that two programs that drive one fleet
share its jobs and its locks and open its vault with one key, and two fleets share neither. The key file is in neither
the fleet's folder, which a person copies or publishes, nor the state folder, which can be made again and which a
cleanup may remove: no folder `state`, `jobs_dir`, `locks_dir`, `logs_dir` or `status_cache` returns holds it, and a
home inside the installed program's state folder is refused. Only this module and `fleet/vaultkey.py` name it; outside
`fleet/` no module names `KEY` or `OWN` or removes what reaches the key, and one reads `key_file` there only where
tests/unit/test_aw_fleet_paths.py lists it with its reason.

Standard library only, and it creates, writes and removes nothing: it says where. The folders are made at `DIR_MODE`
and the files at `FILE_MODE` by the code that writes them.
"""

from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The one variable that moves the home, the state folder and the key file with it. Every test sets it to a directory
# of its own (tests/unit/conftest.py), and the harness passes it on to every run it starts.
VARIABLE = "AGENT_WAREHOUSE_HOME"
# A checkout's home, at its top: git-ignored, and refused by tests/check_no_local_files.sh.
CHECKOUT_HOME = ".aw"
# The folder's name under each of the computer's XDG folders: the installed program's home, state and data.
NAME = "agent-warehouse"
# What this module owns at the top of a home: the computer's own settings, the fleet's files, the state folder, and the
# key that opens the vault.
OWN = ("client.yml", "fleet", "state", "vault-key")
CLIENT, FLEET, STATE, KEY = OWN
HOSTS = "hosts"
# What it owns beneath the state folder, which the workstreams that write there agree on: the jobs, the kernel's
# locks, the run logs, the status cache and this computer's own ID.
BENEATH_STATE = ("jobs", "locks", "logs", "status", "computer")
JOBS, LOCKS, LOGS, STATUS, COMPUTER = BENEATH_STATE
RELEASES, CHECKOUTS, CURRENT = "releases", "checkouts", "current"
# §16.9
STAGED_PREFIX = ".importing-"
# Never this module's. The installed program's home is the folder the roles write a sign-in's files into on every
# machine the product configured (claude_code_login_dir, github_projects_state_dir): those names are reserved, and
# this module never reads, writes or names one as its own. Code that writes a new file into that folder on a machine
# adds its name here.
RESERVED_ON_A_MACHINE = (
    "claude-login.*",
    "claude-login",
    "claude-api-key",
    "gh-login*",
    "gh-device-login",
    "gh-device-flow",
)
# That folder on a machine, as the code that runs there names it: in lib/claude_vm/guest/ alone, and always followed by
# one of the reserved names (tests/unit/test_aw_fleet_paths.py).
ON_A_MACHINE = "~/.config/agent-warehouse"
# The modes the code that writes a fleet's files makes them at.
DIR_MODE = 0o700
FILE_MODE = 0o600

# client.yml's one line this module reads: the key `fleet_home` at the start of a line, then a path, plain or quoted.
_POINTER = re.compile(r"fleet_home:(?P<rest>(?:[ \t].*)?)")
_VALUE = re.compile(r"""(?:"(?P<double>[^"\\]*)"|'(?P<single>[^']*)'|(?P<plain>[^\s"'#].*?))(?:\s+#.*)?""")
# YAML's null, which sets no pointer; and the first characters YAML reads as something other than a plain string.
_NULL = ("", "~", "null", "Null", "NULL")
_NOT_PLAIN = tuple("[]{},&*!|>%@`")
_PROGRAM = Path("lib", "claude_vm")
_MOST_LINKS = 40


class Refused(ValueError):
    """Where the fleet is cannot be worked out: the sentence says why and what to do."""


@dataclass(frozen=True)
class Handed:
    """What a job at a controller is handed in place of the fleet's files its home does not hold (card L58), each read
    in place of a file: machines.yml's text ("" for none) or why it is unread (unlisted), the managed SSH config's text,
    the layers a run against a host reads (overrides.Layers, by host); unread, each host whose files the service could
    not read; controller, the control VM's own ID as the service holds it ("" for none), which a pool's mark is judged
    by; vms, by host, the names of the VMs the service's newest read of it found, a host never read left out (L46r)."""

    machines: str
    unlisted: str
    aliases: str
    layers: Callable[[str | None], Any]
    unread: tuple[str, ...] = ()
    controller: str = ""
    vms: tuple[tuple[str, tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class Home:
    """The fleet's home and what is derived from it.

    ``root`` holds `client.yml` and `fleet/`; ``state`` is the state folder; ``key_file`` the vault's key. ``how`` is
    how the home was reached: ``"variable"``, ``"checkout"`` or ``"installed"``; ``pointer`` the `client.yml` whose
    `fleet_home` was followed, or None.
    """

    root: Path
    state: Path
    key_file: Path
    how: str
    pointer: Path | None = None
    # §16.11
    handed: Handed | None = None


def _user_home(environ: Mapping[str, str]) -> Path:
    """HOME where it is an absolute path, else the account's home from the password database."""
    given = environ.get("HOME", "")
    if os.path.isabs(given):
        return Path(given)
    import pwd

    try:
        found = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        found = ""
    if not os.path.isabs(found):
        raise Refused(
            f"HOME is {given!r}, not an absolute path, and this account (uid {os.getuid()}) has no home in the password"
            " database, so the fleet's folders are not known: set HOME to the account's home folder"
        )
    return Path(found)


def _xdg(environ: Mapping[str, str], variable: str, default: str) -> Path:
    """An XDG folder: the variable where it holds an absolute path, else its default under the user's home. A relative
    or empty value is ignored, as the XDG Base Directory specification says."""
    given = environ.get(variable, "")
    return Path(os.path.normpath(given)) if os.path.isabs(given) else _user_home(environ) / default


def installed(
    environ: Mapping[str, str] | None = None, program_root: str | os.PathLike[str] | None = None
) -> tuple[Path, Path, Path]:
    """The installed program's three folders on this computer: its home (the config folder's), its state folder, and
    the data folder that holds its key file and its releases, which for a release at program_root is the one it sits
    in (`sitting`), whatever XDG_DATA_HOME says now."""
    env = os.environ if environ is None else environ
    data = _xdg(env, "XDG_DATA_HOME", ".local/share") / NAME
    sits = None if program_root is None else sitting(program_root)
    return (
        _xdg(env, "XDG_CONFIG_HOME", ".config") / NAME,
        _xdg(env, "XDG_STATE_HOME", ".local/state") / NAME,
        data if sits is None or _same(sits, data) else sits,
    )


def sitting(program_root: str | os.PathLike[str]) -> Path | None:
    """The data folder a release at program_root sits in, by its real path: <data>/releases/<tag>, holding its
    release.json, <data> a folder named as the program's data folder is. None where program_root is no release."""
    real = _real(Path(program_root))
    if (real / "release.json").is_file() and real.parent.name == RELEASES and real.parent.parent.name == NAME:
        return real.parent.parent
    return None


def config_home(environ: Mapping[str, str] | None = None) -> Path:
    """The person's own configuration folder, as the XDG Base Directory specification gives it (`_xdg`), where another
    program keeps its settings: `code` reads an editor's there (card G17). Refused where the home is not known."""
    return _xdg(os.environ if environ is None else environ, "XDG_CONFIG_HOME", ".config")


def _absolute(value: str, environ: Mapping[str, str], what: str) -> Path:
    """value as an absolute folder, a leading ~ the user's home."""
    if value == "~" or value.startswith("~/"):
        value = str(_user_home(environ)) + value[1:]
    if not os.path.isabs(value):
        raise Refused(f"{what} is {value!r}, which is not an absolute path: give the folder of the fleet's files whole")
    return Path(os.path.normpath(value))


def user_home(environ: Mapping[str, str] | None = None) -> Path:
    """The user's home folder, which a leading ~ names: HOME where it is an absolute path, else the account's home from
    the password database. Raises Refused where neither is one."""
    return _user_home(os.environ if environ is None else environ)


def _content(lines: list[str]) -> list[str]:
    """The lines YAML reads as more than white space or a comment."""
    return [line for line in lines if line.strip() and not line.strip().startswith("#")]


def _flow(lines: list[str]) -> bool:
    """Whether the text is one flow mapping, {...}, past its directives and a document's start: YAML then reads its
    keys wherever they stand, never one on each line."""
    for line in _content(lines):
        if line.startswith("%") or line.rstrip() == "---":
            continue
        return (line[3:] if line.startswith("--- ") else line).lstrip().startswith("{")
    return False


def _continued(after: list[str]) -> bool:
    """Whether the first line after an empty value that YAML reads is that value's: indented, or an item of a list."""
    later = _content(after)
    return bool(later) and (
        later[0][:1] in (" ", "\t") or later[0].rstrip() == "-" or later[0].startswith(("- ", "-\t"))
    )


def pointer_in(text: str, client: Path, environ: Mapping[str, str]) -> Path | None:
    """The folder a client.yml's text names with its one fleet_home line, or None where it names none: the line read
    narrowly, by the standard library, and what YAML would read otherwise refused (a value on the line after the key,
    a flow mapping that names the key), so that a reader of the file as YAML never reads a home this did not."""
    lines = text.splitlines()
    if _flow(lines) and "fleet_home" in text:
        raise Refused(
            f"{client} is one flow mapping ({{...}}) that names fleet_home: write a key on each line, and the fleet's"
            " home as fleet_home: /the/folder"
        )
    found = [(at, match["rest"].strip()) for at, line in enumerate(lines) if (match := _POINTER.fullmatch(line))]
    if len(found) > 1:
        raise Refused(f"{client} says fleet_home more than once: keep the one line that names the fleet's home")
    if not found:
        return None
    at, rest = found[0]
    if not rest or rest.startswith("#"):
        if _continued(lines[at + 1 :]):
            raise Refused(f"{client}'s fleet_home is not one plain path: write it as fleet_home: /the/folder")
        return None
    value = _VALUE.fullmatch(rest)
    if value is None or rest.startswith(_NOT_PLAIN):
        raise Refused(f"{client}'s fleet_home is not one plain path: write it as fleet_home: /the/folder")
    if value["plain"] in _NULL:
        return None
    named = next(part for part in (value["double"], value["single"], value["plain"]) if part is not None)
    return _absolute(named, environ, f"{client}'s fleet_home")


def _pointer(client: Path, environ: Mapping[str, str]) -> Path | None:
    """The folder client.yml's fleet_home line names, or None where it has none (or no client.yml exists)."""
    try:
        text = client.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise Refused(f"{client} cannot be read ({error}): the fleet's home is not known") from None
    return pointer_in(text, client, environ)


def _real(path: Path) -> Path:
    """path as the file system resolves it, every link read. It only reads, and a part that does not exist yet is kept
    as written. A disk that ignores case (macOS's, by default) still gives one folder two real paths: `inside` asks the
    file system which folder each is."""
    return Path(os.path.realpath(path))


def _anchored(path: Path) -> tuple[Path, tuple[str, ...]]:
    """path's deepest part that exists, and the names below it that do not yet, as written."""
    here, below = path, ()
    while not os.path.exists(here) and here.parent != here:
        here, below = here.parent, (here.name, *below)
    return here, below


def _identical(a: Path, b: Path) -> bool:
    """Whether a and b, which exist, are one file by the file system's own identity (device and inode)."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def inside(path: str | os.PathLike[str], folder: str | os.PathLike[str]) -> bool:
    """Whether path is folder or lies beneath it, however either is spelled: each made a real path, every link read,
    then the deepest part of folder that exists found among path's parts by its identity (os.path.samefile), never by
    its text, so that a disk that ignores case spells no folder two ways; the names below it that do not exist yet are
    compared as text. It only reads."""
    path, folder = _real(Path(path)), _real(Path(folder))
    top, wanted = _anchored(folder)
    here, names = _anchored(path)
    while True:
        if _identical(here, top):
            return names[: len(wanted)] == wanted
        if here.parent == here:
            return False
        here, names = here.parent, (here.name, *names)


def _same(a: Path, b: Path) -> bool:
    return inside(a, b) and inside(b, a)


def _fleet_s(where: Home) -> tuple[Path, Path, Path]:
    return where.root, where.state, where.key_file


def holds(where: Home, path: str | os.PathLike[str]) -> bool:
    """Whether path is the fleet's own by its place: in its home or its state folder, or its key file, as inside says
    (every link read, each folder by its identity). It only reads."""
    return any(inside(path, place) for place in _fleet_s(where))


def lies_in(where: Home, folder: str | os.PathLike[str]) -> bool:
    """Whether a place of the fleet's own (its home, its state folder, its key file) is folder or lies beneath it, as
    inside says. It only reads."""
    return any(inside(place, folder) for place in _fleet_s(where))


def paths_in(where: Home, folder: str | os.PathLike[str]) -> list[str] | None:
    """The places of the fleet's own that lie in folder (lies_in), each by its path from folder with every link read;
    None where one lies in it by its identity alone, as through a bind mount. It only reads."""
    real, found = os.path.realpath(folder), list[str]()
    for place in _fleet_s(where):
        if inside(place, folder):
            relative = os.path.relpath(os.path.realpath(place), real)
            if relative == os.pardir or relative.startswith(os.pardir + os.sep):
                return None
            found.append(relative)
    return found


def another_home(path: str | os.PathLike[str], where: Home, environ: Mapping[str, str] | None = None) -> Path | None:
    """The folder of another home's that path lies in, by `inside`: the installed program's config, state or data
    folder, where it is not where's own. The deepest of those and where's root, state folder and key's folder that holds
    path decides, where's own on a tie; None where that is where's own or none holds path. It only reads."""
    config, state, data = installed(environ)
    places = [(where.root, True), (where.state, True), (where.key_file.parent, True)]
    places += [(config, False), (state, False), (data, False)]
    holding = [(len(_real(Path(f)).parts), own, f) for f, own in places if inside(path, f)]
    if not holding:
        return None
    _, own, folder = max(holding, key=lambda each: each[:2])
    return None if own else folder


def others(
    where: Home, environ: Mapping[str, str] | None = None, program_root: str | os.PathLike[str] | None = None
) -> list[Home]:
    """The fleets' homes on this computer other than where that this module names: the installed program's, one at its
    data folder, whose key file is the installed program's too, and the checkout's own at program_root where that is a
    checkout; each only where its fleet's folder is there. It only reads."""
    env = os.environ if environ is None else environ
    config, _, data = installed(env)
    found = [_other(config, "installed", where, env), _other(data, "variable", where, env)]
    if program_root is not None and kind(program_root, env) == "checkout":
        found.append(_other(Path(os.path.abspath(program_root)) / CHECKOUT_HOME, "checkout", where, env))
    return [each for each in found if each is not None]


def _other(root: Path, how: str, where: Home, environ: Mapping[str, str]) -> Home | None:
    """The home at root where its fleet's folder is there and it is not where; None otherwise, or where refused."""
    try:
        if os.path.isdir(root / FLEET) and not _same(root, where.root):
            return _derived(root, how, environ, str(root), None)
    except (Refused, OSError):
        pass
    return None


def _derived(
    root: Path, how: str, environ: Mapping[str, str], named: str, program: Path | None, pointer: Path | None = None
) -> Home:
    config, state, data = installed(environ, program)
    if inside(root, state):
        # The state folder can be made again and a cleanup may remove it: a fleet's files and its key never live there.
        raise Refused(
            f"{named} is {root}, inside {state}, the installed program's state folder, which a cleanup may remove:"
            f" give the fleet a folder outside it ({VARIABLE}, or fleet_home in client.yml)"
        )
    for kept in (data / RELEASES, data / CHECKOUTS):
        if inside(root, kept):
            raise Refused(
                f"{named} is {root}, inside {kept}, the installed program's, which install replaces and a cleanup"
                f" removes: give the fleet a folder outside it ({VARIABLE}, or fleet_home in client.yml)"
            )
    if _same(root, config):
        # The installed program's own home, however it was reached or spelled: its state and its key are its own
        # folders', never inside the config folder, which people publish.
        return Home(root, state, data / KEY, how, pointer)
    return Home(root, root / STATE, root / KEY, how, pointer)


def _as_written(folder: Path) -> str:
    """folder as a fleet_home line's value that `pointer_in` reads back whole: plain where it can be, else quoted."""
    text = str(folder)
    read = _VALUE.fullmatch(text)
    if read is not None and read["plain"] == text == text.strip() and not text.startswith(_NOT_PLAIN):
        return text
    return f"'{text}'" if "'" not in text else f'"{text}"'


def _another(place: Path, real: Path, aw: Path, folder: Path, whose: str, target: Path | None) -> str:
    link = "is a link to" if os.path.islink(place) else "reaches through a link"
    where = whose if _same(real, folder) else f"inside {folder}, {whose}"
    that, value = ("a fleet kept elsewhere", "/the/folder") if target is None else ("that fleet", _as_written(target))
    return (
        f"{place} {link} {real}, {where}: a checkout's {CHECKOUT_HOME} reaches no other home through a link, so take it"
        f" out; to drive {that} from this checkout, write fleet_home: {value} in {aw / CLIENT}"
    )


def _hops(top: Path, names: tuple[str, ...]) -> list[Path]:
    """Each place the file system passes from the real folder top down names, in order, each a real folder and one
    name: a link's own text is read in its turn, its parent the real folder it is in, never a path's text made real.
    Refused past the links the kernel follows (Linux's 40), never cut short unsaid."""
    here, todo = top, list(names)
    hops: list[Path] = []
    links = 0
    while todo:
        name = todo.pop(0)
        if name == "..":
            here = here.parent
            continue
        step = here / name
        hops.append(step)
        try:
            target = Path(os.readlink(step))
        except OSError:
            here = step
            continue
        links += 1
        if links > _MOST_LINKS:
            raise Refused(
                f"{top.joinpath(*names)} goes through more than {_MOST_LINKS} links, more than the file system follows:"
                f" a checkout's {CHECKOUT_HOME} reaches its fleet through none of them, so take them out"
            )
        todo[:0] = target.parts[1:] if target.is_absolute() else target.parts
        here = Path(target.anchor) if target.is_absolute() else here
    return hops


def _a_checkout_s(folder: Path, environ: Mapping[str, str]) -> bool:
    """Whether folder is a checkout of agent-warehouse's `.aw`, by its identity, or by its name where it is none yet;
    one whose checkout cannot be told (an error of the look) is taken for one."""
    if not (folder.name == CHECKOUT_HOME or _identical(folder, folder.parent / CHECKOUT_HOME)):
        return False
    try:
        return kind(folder.parent, environ) == "checkout" and (folder.parent / _PROGRAM).is_dir()
    except OSError:
        return True


def _places(aw: Path) -> Iterator[Path]:
    """A checkout's home, the names at its top, the fleet's hosts and each host's folder, and the state's names."""
    yield aw
    yield from (aw / name for name in OWN)
    hosts = aw / FLEET / HOSTS
    yield hosts
    names: list[str] = []
    with contextlib.suppress(OSError):
        names = sorted(os.listdir(hosts))
    yield from (hosts / name for name in names)
    yield from (aw / STATE / name for name in BENEATH_STATE)


def _apart(this: Path, aw: Path, environ: Mapping[str, str], program: Path) -> None:
    """Refuse a place of this checkout's home (`_places`) that is, or goes through, a link and so reaches one of the
    installed program's folders or lies within one (`inside`), or passes another checkout's home at any hop. Where aw
    is no link, a place that stays within it reaches no other home."""
    config, state, data = installed(environ, program)
    folders: list[tuple[Path, str, Path | None]] = [
        (config, "the installed program's home", config),
        (state, "the installed program's state folder", None),
        (data, "the installed program's data folder", None),
    ]
    top = _real(aw.parent)
    own = not any(os.path.islink(hop) for hop in _hops(top, (aw.name,)))
    for place in _places(aw):
        hops = _hops(top, place.relative_to(aw.parent).parts)
        linked = [at for at, hop in enumerate(hops) if os.path.islink(hop)]
        if not linked:
            continue
        found = [each for each in folders if inside(place, each[0]) and not (own and inside(place, aw))]
        others = [hop for hop in hops[linked[0] + 1 :] if _a_checkout_s(hop, environ)]
        found += [(hop, f"the home of the checkout {hop.parent}", hop) for hop in others if not _same(hop.parent, this)]
        if found:
            raise Refused(_another(place, _real(place), aw, *found[0]))


def kind(program_root: str | os.PathLike[str], environ: Mapping[str, str] | None = None) -> str | None:
    """What the program running is: ``"installed"``, a release, whose tree holds `release.json` and sits in a data
    folder's `releases/` (`sitting`, whatever environ says) - a clone of its tag, so told by both before its `.git`;
    ``"checkout"``, a tree with a `justfile` and a `.git` (a folder, or a worktree's file); None for anything else."""
    program = Path(os.path.abspath(program_root))
    if sitting(program) is not None:
        return "installed"
    if (program / "justfile").is_file() and (program / ".git").exists():
        return "checkout"
    return None


def _default(program: Path, how: str, environ: Mapping[str, str]) -> Path:
    return program / CHECKOUT_HOME if how == "checkout" else installed(environ, program)[0]


def own(where: Home, program_root: str | os.PathLike[str], environ: Mapping[str, str] | None = None) -> bool:
    """Whether where is the program's own home before any pointer, a checkout's .aw or the installed program's, by the
    file system's identity however it was reached; never for a program that is neither."""
    env = os.environ if environ is None else environ
    program = Path(os.path.abspath(program_root))
    how = kind(program, env)
    return how is not None and _same(where.root, _default(program, how, env))


def home(program_root: str | os.PathLike[str], environ: Mapping[str, str] | None = None) -> Home:
    """The fleet's home for the program at program_root, with its state folder and its key file. Reads at most two
    client.yml files and creates nothing. Raises Refused, with the way out, where it cannot be worked out."""
    env = os.environ if environ is None else environ
    given = env.get(VARIABLE, "")
    program = Path(os.path.abspath(program_root))
    if given:
        named = _absolute(given, env, VARIABLE)
        if _a_checkout_s(named, env):
            _apart(named.parent, named, env, program)
        return _derived(named, "variable", env, VARIABLE, program)
    how = kind(program, env)
    if how is None:
        raise Refused(
            f"{program} is neither a checkout of agent-warehouse (a justfile and a .git) nor an installed release"
            f" (release.json), so the fleet's home is not known: set {VARIABLE} to its folder"
        )
    default = _default(program, how, env)
    if how == "checkout":
        _apart(program, default, env, program)
    client = default / CLIENT
    target = _pointer(client, env)
    if target is None or _same(target, default):
        return _derived(default, how, env, "the fleet's home", program)
    if _a_checkout_s(target, env):
        _apart(target.parent, target, env, program)
    again = _pointer(target / CLIENT, env)
    # A target's own home named again is no pointer, as at the default home; any other is a second one.
    if again is not None and not _same(again, target):
        raise Refused(
            f"{client} points at {target}, whose client.yml points again: fleet_home is followed once, so take one of"
            " the two lines out"
        )
    return _derived(target, how, env, f"{client}'s fleet_home", program, pointer=client)


def fleet_dir(where: Home) -> Path:
    """What a person copies to a second computer: hosts/<name>/, settings.yml, machines.yml, vault.age, fleet.json."""
    return where.root / FLEET


def staging(where: Home, folder: str | os.PathLike[str]) -> Home:
    """A home at folder, made in where's root beside its fleet folder, its state folder and key file at its top: the
    files fleet/importing.py stages before its fleet folder is renamed into where's."""
    root = Path(folder)
    return Home(root, root / STATE, root / KEY, where.how)


def held(folder: str | os.PathLike[str]) -> Home:
    """A home at folder, its state folder and key file at its top: the fleet a controller holds, as its service reads
    it (control/service/opened.py)."""
    root = Path(folder)
    return Home(root, root / STATE, root / KEY, "variable")


def client_file(where: Home) -> Path:
    """The computer's own settings and its current host, which never travel."""
    return where.root / CLIENT


def bootstrap_record(where: Home) -> Path:
    """control's bootstrap record (control/bootstrap.py's RECORD in client/state.py's folder), which init --export
    --recipient marks (export.py's keyed) with no import of control's."""
    return where.state / "controller" / "bootstrap.json"


def retire_record(where: Home) -> Path:
    """control's record of a retire's steps (control/retire.py's FILE in client/state.py's folder), which init --rekey
    reads for a take-over's list (engine/rekey.py's taken_over) with no import of control's."""
    return where.state / "controller" / "retire.json"


def state(where: Home) -> Path:
    """What can be made again, which a cleanup may remove: the jobs, the locks, the logs, the status cache, this
    computer's own ID."""
    return where.state


def key_file(where: Home) -> Path:
    """The file that opens the vault: in a folder of the computer's own that is neither published nor disposable."""
    return where.key_file


def jobs_dir(where: Home) -> Path:
    return where.state / JOBS


def locks_dir(where: Home) -> Path:
    return where.state / LOCKS


def logs_dir(where: Home) -> Path:
    return where.state / LOGS


def status_cache(where: Home) -> Path:
    return where.state / STATUS


def computer_file(where: Home) -> Path:
    return where.state / COMPUTER


def control_dir(environ: Mapping[str, str] | None = None) -> Path:
    """The one shared control directory of every SSH connection (route.hop_settings' default): short, as a socket's
    path must be, the account's alone, the same for every fleet on the computer, and the one layer 1's Ansible and the
    status probe use."""
    return _user_home(os.environ if environ is None else environ) / ".ansible" / "cp"
