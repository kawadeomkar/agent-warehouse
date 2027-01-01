"""What the new engine's tests share: each test kept off this machine in its own process, and tools/aw run as a person
runs it.

A test of the new engine is a file tests/unit/test_aw_*.py, or the add-on's test_control_*.py. tests/unit/conftest.py
marks every test there `engine`, which `just test engine` runs alone, and registers this kit, so that its fixtures are
every test's:

- `engine_guard`, which no test asks for: for every test the marker selects, and no other, its own process gets HOME and
  the XDG folders in the test's own home (conftest.py's `aw_home`, AGENT_WAREHOUSE_HOME), XDG_RUNTIME_DIR a folder at
  0700 beside it (`runtime`), where aw vault's document goes, vault_verb.SHM a folder of its own (`shm`), and
  vaultkey.undumpable a stand-in that records each call (`Guard.undumpable`), failing stand-ins first on PATH and
  BROWSER one of them, GIT_CONFIG_NOSYSTEM, every variable gone but harness.PASSED_ON's and the kit's own, and no
  connection over IP but to loopback; once the test ends, a stand-in that was reached or a connection that was refused
  fails it, and every process still in a session the stand-in ssh started a machine's command in is ended
  (`end_sessions`);
- `home`: that home, made.

A test reaches the program through this kit and no other way (tests/unit/test_aw_guards.py reads every test file's
syntax tree for one):

- `run_aw(*words, home=...)`: tools/aw under `python -I`, in an environment built from a list of names
  (`harness.PASSED_ON`) and the home's own, never this process's whole one; with failing stand-ins first on PATH, for a
  browser opener, a clipboard and this machine's tailscale, gh and claude (`harness._desktop`), and for its ssh,
  ansible-playbook and login keychain (`harness._refused`), and a test's own programs ahead of them only by
  `first_on_path`; GIT_CONFIG_NOSYSTEM, so that no git there runs the system config's credential helper (macOS's login
  keychain); stdin /dev/null unless a test gives one, a process group of its own, ended whole on a timeout; a run of
  `aw vault` with its sweep's places the test's own (`OWN_SHM`: SHM `shm`, and TMPDIR `temporary` where the test gives
  none); and a test that fails if the run reached a stand-in;
- `aw_at_a_terminal(*words, home=...)`: the same at a pseudo-terminal of its own (`harness._at_a_pseudo_terminal`);
  with `background=True`, in a process group of its own that is never the terminal's foreground, as a shell's `aw init
  &` starts it, under a session leader of the kit's own that ends it, and fails the test, where the terminal stops it;
  with `layer1=Layer1(play, connections)`, the run's system play swapped for a play of the test's own and each machine
  reached over F3's test-only local connection, as test_aw_configure.py's Swapped does in the test's own process, so
  that a stop of layer 1's child goes through the run's own ladder (`SWAPPED`, the kit's alone to start), and with its
  `markers` each listed machine's marker read, written and removed, and its base read (J8), by J5's helper in a folder
  of the test's own that stands for / on it, and with its `patched` each module's values set (a release's sudo and
  folders, card J13); `run_aw` takes `layer1=` too, for such a run with no terminal;
- `nested_aw(*words, home=...)`: tools/aw's argv as run_aw starts it, `OWN_SHM` and all (and with `layer1=`, its play
  swapped), for a program of the test's own (a stand-in editor, or a shell) to start inside a run of the kit's, whose
  environment it inherits; a test never writes that argv itself;
- `run_launcher(*words, home=...)`: the launcher at the checkout's top, aw, which runs tools/aw, run by its path as a
  person runs it, in run_aw's environment and with the suite's own Python as PYTHON unless a test names another: this
  checkout's, a link to it, or a copy of it in a checkout a test made, and never this checkout's asked to install;
  `on_path(home)` is a folder of the test's own whose aw is a link to a launcher, for `first_on_path`, so that aw on
  PATH is that launcher and every line it prints says aw, as a person who linked it there reads them;
- `imports_of(*words, home=...)`: the modules a run loaded, from python's `-X importtime`; and with `module=`, what
  importing that one module of this checkout's lib/ loaded;
- `searched_for(secrets, *paths)`: which files hold one of the secrets, failing a search that read nothing;
- `owned_as_recorded(config)`: the Owned of a VM whose configuration a test read, as though its notes held its own
  record, for the tests of what a write sends: the one place outside pve/ownership.py's Member.read that marks a
  Member read (tests/unit/test_aw_ownership.py's scan names it); every other test owns through a read.
- `ctrl_c_as_the_read_begins(read)`: read(stdin) called in the test's own thread, its standard input a pseudo-terminal
  of its own, with a Ctrl-C due once the question's own wait is called that nothing interrupts the wait for: what it
  came to, and whether a typed Enter was needed to end it (`RETURNED_FIRST` where the read returned before the Ctrl-C
  was due, and none was sent), for each question of a verb that is no run (tui/typed.py's read).

docs/architecture/testing.md §11.1 says how the suite holds them.
"""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import IO

import harness
import pytest

from claude_vm.fleet import paths
from claude_vm.schema import words
from claude_vm.secret import Secret

AW = harness.REPO / "tools" / "aw"
# The launcher at the checkout's top, which runs tools/aw with the Python of the environment the checkout runs.
LAUNCHER = harness.REPO / "aw"
# The module every run of tools/aw imports, whatever it was asked: a list of imports without it read nothing.
ENTRY = "claude_vm.cli.main"
# A module imports_of is asked about: a dotted name, each part an identifier, held whole before it goes into -c.
MODULE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
# What a test's env= never sets, beside every XDG_ variable: what points a run at its home or finds the stand-ins, and
# GIT_CONFIG_NOSYSTEM, which keeps git off this computer's system config and its credential helper. The home is home=,
# a program of the test's own goes first on PATH by first_on_path, and GIT_CONFIG_NOSYSTEM may be said again as itself.
HELD = frozenset({"PATH", "HOME", "BROWSER", paths.VARIABLE, "GIT_CONFIG_NOSYSTEM"})
# What a held name may be set to all the same: the value the kit gives it already.
HELD_AS = {"GIT_CONFIG_NOSYSTEM": "1"}
# pytest's own, which it sets again for each phase of a test: kept in an engine test's process, never passed to a run.
PYTEST_OWN = "PYTEST_CURRENT_TEST"


def runtime(home: Path) -> Path:
    """The person's runtime folder of every run from home, XDG_RUNTIME_DIR, made at 0700 on first use: beside the home,
    never in it, as logind's /run/user/<uid> is a folder of the person's own that no fleet holds."""
    folder = home.parent / f"{home.name}.runtime"
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)
    return folder


def shm(home: Path) -> Path:
    """The memory-backed folder every run of aw vault from home takes for /dev/shm (vault_verb.SHM), as an engine test's
    own process does, made at 0700 on first use beside the home: so that the sweep of a test's aw vault
    (vault_verb.swept) lists and deletes nothing of this machine's own /dev/shm."""
    folder = home.parent / f"{home.name}.shm"
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)
    return folder


def temporary(home: Path) -> Path:
    """The temporary folder (TMPDIR) of a run of aw vault from home whose test gives none, made at 0700 on first use
    beside the home: so that its sweep deletes nothing of this machine's own temporary folder."""
    folder = home.parent / f"{home.name}.tmp"
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)
    return folder


def home_variables(home: Path) -> dict[str, str]:
    """What points a run at home: the fleet's home (AGENT_WAREHOUSE_HOME), the person's (HOME), its XDG folders, and its
    runtime folder (runtime)."""
    return {
        paths.VARIABLE: str(home),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_RUNTIME_DIR": str(runtime(home)),
    }


def _passed_on(name: str) -> bool:
    """Whether a run, and an engine test's own process, keeps name from the shell running pytest: harness.PASSED_ON's
    names and the locale's."""
    return name in harness.PASSED_ON or name.startswith("LC_")


def stand_ins(home: Path) -> Path:
    """The folder of the stand-ins of every run from home - its .desktop and its .refused - made on first use: beside
    the home, never in it, so that the home holds only what a run made."""
    root = home.parent / f"{home.name}.stand-ins"
    root.mkdir(exist_ok=True)
    harness._desktop(root)
    harness._refused(root)
    return root


def _path(root: Path, first: Iterable[str | Path], inherited: str) -> str:
    """A PATH: first, then the stand-ins under root, then the rest of inherited."""
    standing = [str(root / ".refused"), str(root / ".desktop")]
    rest = [entry for entry in inherited.split(os.pathsep) if entry not in standing]
    return os.pathsep.join([*map(str, first), *standing, *rest])


def _own_folder(folder: str | Path, own: Path) -> Path:
    """folder, a test's own folder of programs, held to the test's own directory own: a system folder put first would
    give the test this machine's real ssh, security or browser opener ahead of the stand-ins."""
    path = Path(folder)
    if not path.is_absolute() or not path.resolve().is_relative_to(own.resolve()):
        pytest.fail(
            f"first_on_path takes a folder of the test's own directory, {own}: {folder} is not one, and a folder put"
            " ahead of the stand-ins must never hold this machine's own programs"
        )
    return path


# The options whose run carries the folder it starts in as a repository sync's source (cli/started.py's SOURCES).
CARRYING = ("--project", "--session")


def own_start(where: Path, home: Path, words: Iterable[str] = ()) -> Path:
    """where, the folder a run of words starts in, held to the temporary folders, where every test's own directory is,
    or this checkout, but for a run given an option of CARRYING, which carries its start (cli/started.py): one of the
    developer's own repositories, this checkout among them, would be carried to a VM."""
    found = where.resolve()
    carries = any(word.partition("=")[0] in CARRYING for word in words)
    allowed = (home.parent, Path(tempfile.gettempdir()), *(() if carries else (harness.REPO,)))
    if not any(found.is_relative_to(folder.resolve()) for folder in allowed):
        pytest.fail(
            f"a run of aw starts in a temporary folder, as the test's own directory, {home.parent}, is, or, given"
            f" neither {' nor '.join(CARRYING)}, this checkout: {where} is neither, and a repository there would be a"
            " sync's source"
        )
    return where


def _no_own_source(patch: pytest.MonkeyPatch) -> None:
    """Fail a test whose own process hands a run this checkout, or a folder of it, as a repository sync's source."""
    from claude_vm.cli import started

    given = started.source

    def source(*args: object, **named: object) -> started.Source | None:
        found = given(*args, **named)  # type: ignore[arg-type]
        if found is not None and Path(found.folder).resolve().is_relative_to(harness.REPO.resolve()):
            pytest.fail(f"a run of this test's own process carries this checkout as a sync's source: {found.folder}")
        return found

    patch.setattr(started, "source", source)


# The file in a test's stand-ins folder where the stand-in ssh records the session it starts each command in.
SESSIONS = ".sessions"
# How long end_sessions looks again for what is still in a session it signalled, a fork under way among it.
ENDING = 5.0


def sessions(root: Path, machine: str | None = None) -> list[int]:
    """The id of each session the stand-in ssh started a command in, as root (stand_ins()) records them: each the pid
    of the command it started, which leads it; of the machine named alone where one is."""
    kept = harness._json_lines(root / SESSIONS)
    return [each["session"] for each in kept if machine is None or each["machine"] == machine]


def _living() -> dict[int, bool]:
    """Every process of this computer by its pid, and whether it has exited and waits to be reaped (a zombie)."""
    if os.path.isdir("/proc/self"):
        found = {}
        for name in os.listdir("/proc"):
            if name.isdigit():
                try:
                    stat = Path("/proc", name, "stat").read_text()
                except OSError:
                    continue
                found[int(name)] = stat.rpartition(")")[2].split()[0] == "Z"
        return found
    listed = subprocess.run(["/bin/ps", "-A", "-o", "pid=,stat="], capture_output=True, text=True, check=True)
    return {
        int(pid): stat.startswith("Z") for pid, stat in (line.split(None, 1) for line in listed.stdout.splitlines())
    }


def in_sessions(ids: Iterable[int]) -> list[int]:
    """Every process not yet exited that is in one of the sessions ids now, by its session's id (os.getsid)."""
    wanted = set(ids)
    if not wanted:
        return []
    found = []
    for pid, exited in _living().items():
        if exited or pid == os.getpid():
            continue
        try:
            if os.getsid(pid) in wanted:
                found.append(pid)
        except OSError:
            continue
    return sorted(found)


def end_sessions(root: Path) -> list[int]:
    """Every process still in a session the stand-in ssh recorded under root sent SIGKILL, by its own pid, looked for
    again until none is left or ENDING has passed: what a test left on its machines. The pids it signalled."""
    ids = sessions(root)
    ended: set[int] = set()
    until = time.monotonic() + ENDING
    while ids and time.monotonic() < until:
        found = in_sessions(ids)
        if not found:
            break
        for pid in found:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        ended.update(found)
        time.sleep(0.02)
    return sorted(ended)


# Every tool a stand-in stands in for, in a test's own process and in a run: the desktop's, the guarded and the refused.
STOOD_IN = (*harness.DESKTOP_TOOLS, *harness.GUARDED_TOOLS, *harness.REFUSED_TOOLS)


def off_path(path: str, root: Path, first: Iterable[Path] = ()) -> list[str]:
    """Each tool a stand-in stands in for that path finds first in a folder that is neither a stand-in's under root nor
    one of first, a test's own put first on purpose, where it was found: none, while the stand-ins hold."""
    allowed = {root / ".refused", root / ".desktop", *map(Path, first)}
    found = {tool: shutil.which(tool, path=path) for tool in STOOD_IN}
    return [f"{tool} at {where}" for tool, where in found.items() if where and Path(where).parent not in allowed]


# ---------------------------------------------------------------- the guard of an engine test's own process ----


class Offline(OSError):
    """What an engine test's own process meets when it looks up a name or connects past loopback."""


@dataclasses.dataclass
class Guard:
    """An engine test's guard: the folder of its stand-ins, and each lookup or connection it refused, said. Its changes
    are a MonkeyPatch of its own, which a test's monkeypatch.undo() never reaches; own is the test's own directory, and
    first the folders of its own programs a test put first on PATH (first_on_path); undumpable, the function that called
    vaultkey.undumpable, by its name, at each call, which the guard stands in for in this process."""

    stand_ins: Path
    refused: list[str]
    own: Path
    patch: pytest.MonkeyPatch
    first: list[Path] = dataclasses.field(default_factory=list)
    undumpable: list[str] = dataclasses.field(default_factory=list)

    def first_on_path(self, folder: str | Path) -> Path:
        """A folder of the test's own programs - a stand-in ssh, say - first on PATH in the test's own process, ahead of
        the stand-ins, which stay: held to the test's own directory, and undone with the guard."""
        path = _own_folder(folder, self.own)
        self.patch.setenv("PATH", os.pathsep.join([str(path), os.environ.get("PATH", os.defpath)]))
        self.first.append(path)
        return path

    def held(self, when: str) -> None:
        """Fail the test where its own process's PATH no longer finds every tool a stand-in stands in for at the
        stand-in, or at a folder the test put first: a PATH of the test's own took the stand-ins away. Or where its
        process no longer has GIT_CONFIG_NOSYSTEM=1: its git would read this computer's system config again, and
        macOS's names the login keychain's credential helper."""
        if os.environ.get("GIT_CONFIG_NOSYSTEM") != "1":
            pytest.fail(
                f"{when}, this test's own process had no GIT_CONFIG_NOSYSTEM=1, which the guard gave it: never lift"
                " it - a git of the test's would read this computer's system config and run its credential helper"
            )
        found = off_path(os.environ.get("PATH", ""), self.stand_ins, self.first)
        if found:
            pytest.fail(
                f"{when}, this test's own PATH found this machine's own programs ahead of the stand-ins ("
                + ", ".join(found)
                + "): never set PATH in an engine test - put a folder of its own first with"
                " engine_guard.first_on_path(dir), or first_on_path=(dir, ...) for a run of the kit's"
            )


def _loopback(host: object) -> bool:
    """Whether host, as getaddrinfo or connect is given it, is this machine's loopback: none, localhost, or a loopback
    address. Any other name is not: looking it up is already the network's."""
    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    if host in (None, "", "localhost"):
        return True
    try:
        address = ipaddress.ip_address(str(host).strip("[]"))
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_loopback


def _offline(monkeypatch: pytest.MonkeyPatch, guard: Guard) -> None:
    """socket.getaddrinfo and a socket's connect and connect_ex over IP refused in this process, for the test's length,
    for anything that is not loopback; each refusal kept in guard. A local socket by its path is not refused."""
    lookup, connect, connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex

    def refuse(what: str) -> None:
        said = (
            f"{what}: an engine test reaches nothing past loopback - start a fake of tests/molecule/ on loopback"
            " (harness._serve) and point the code at it"
        )
        guard.refused.append(said)
        raise Offline(errno.ENETUNREACH, said)

    def getaddrinfo(host, port, *args, **kwargs):
        if not _loopback(host):
            refuse(f"looking up {host!r}")
        return lookup(host, port, *args, **kwargs)

    def held(original):
        def connecting(sock, address):
            host = address[0] if isinstance(address, tuple) and address else address
            if sock.family in (socket.AF_INET, socket.AF_INET6) and not _loopback(host):
                refuse(f"connecting to {host!r}")
            return original(sock, address)

        return connecting

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", held(connect))
    monkeypatch.setattr(socket.socket, "connect_ex", held(connect_ex))


# Where an engine test's guard is kept on its item, for the check at the end of the test's call.
GUARD = pytest.StashKey[Guard]()


def _kept_dumpable(monkeypatch: pytest.MonkeyPatch, guard: Guard, home: Path) -> None:
    """vaultkey.undumpable recorded in guard and never run in this process, whose core limit and dumpable flag stay as
    they were for the next test's children, a core test's stand-in among them; vault_verb.SHM the test's own (shm)."""
    from claude_vm.fleet import vault_verb, vaultkey

    monkeypatch.setattr(vaultkey, "undumpable", lambda: guard.undumpable.append(sys._getframe(1).f_code.co_name))
    monkeypatch.setattr(vault_verb, "SHM", str(shm(home)))


@pytest.fixture(autouse=True)
def engine_guard(request, aw_home: Path) -> Iterator[Guard | None]:
    """An engine test's own process kept off this machine, as a run of tools/aw is: for every test the `engine` marker
    selects, and no other, so that no test asks for it. HOME and the XDG folders in aw_home; the stand-ins first on PATH
    and BROWSER one of them; GIT_CONFIG_NOSYSTEM; every variable removed but harness.PASSED_ON's, the locale's, the
    kit's own and pytest's PYTEST_CURRENT_TEST; no lookup or connection over IP but to loopback. All of it is a
    MonkeyPatch of the guard's own, undone at its own teardown, so a test's monkeypatch.undo() leaves it in place. Once
    the test's call ends, and again at teardown, a PATH that finds this machine's own programs ahead of the stand-ins
    fails it; once the test ends, a stand-in that was reached, or a connection that was refused, fails it. PATH is what
    holds a program here: one started by its absolute path, /usr/bin/security say, is not caught. pytest makes a fixture
    of a wider scope before this and ends it after: tests/unit/test_aw_guards.py holds every such fixture of an engine
    file to a list."""
    if request.node.get_closest_marker("engine") is None:
        yield None
        return
    root = stand_ins(aw_home)
    kept = {*home_variables(aw_home), "BROWSER", PYTEST_OWN}
    patch = pytest.MonkeyPatch()
    try:
        for name in [name for name in os.environ if not _passed_on(name) and name not in kept]:
            patch.delenv(name)
        for name, value in home_variables(aw_home).items():
            patch.setenv(name, value)
        patch.setenv("PATH", _path(root, (), os.environ.get("PATH", os.defpath)))
        patch.setenv("BROWSER", str(root / ".desktop" / "open"))
        patch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        guard = Guard(root, [], aw_home.parent, patch)
        _offline(patch, guard)
        _kept_dumpable(patch, guard, aw_home)
        _no_own_source(patch)
        request.node.stash[GUARD] = guard
        yield guard
        guard.held("at its teardown")
        harness._fail_if_the_desktop_was_reached(root)
        if guard.refused:
            pytest.fail("this test reached past loopback:\n" + "\n".join(guard.refused))
    finally:
        end_sessions(root)
        patch.undo()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item):
    """An engine test's own PATH checked as its call ends, before the test's own monkeypatch is undone: a PATH it set
    there that finds this machine's own programs ahead of the stand-ins fails it."""
    result = yield
    guard = item.stash.get(GUARD, None)
    if guard is not None:
        guard.held("as its call ended")
    return result


# The one table of verbs as this process imported it, which every test leaves as it found it (table_left).
TABLE = tuple(words.VERBS.items())


def table_left() -> str | None:
    """None where words.VERBS holds TABLE's rows in TABLE's order; else the table put back as TABLE, and what was left
    said: a row gone, added, other or moved, as monkeypatch.delitem's undo moves the row it puts back to the end."""
    left = tuple(words.VERBS.items())
    if left == TABLE:
        return None
    words.VERBS.clear()
    words.VERBS.update(TABLE)
    return (
        "this test left the table of verbs (words.VERBS) changed, which help's listing and every later test in this"
        f" process read in its order: its rows were {', '.join(name for name, _ in left)}; put back as imported"
    )


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None):
    """Every test, once its fixtures and its own monkeypatch have ended: one that left the table of verbs changed fails
    at its teardown, the table put back first, so that it alone fails and never a later test (table_left)."""
    result = yield
    said = table_left()
    if said is not None:
        pytest.fail(said)
    return result


@pytest.fixture
def home(aw_home: Path) -> Path:
    """This test's own home, made: the directory conftest.py's aw_home names AGENT_WAREHOUSE_HOME, which engine_guard
    has made HOME and the XDG folders' home in this process too. No second mechanism: the home is aw_home's."""
    aw_home.mkdir()
    return aw_home


# ---------------------------------------------------------------- tools/aw run as a person runs it ----


def environment(
    home: Path, env: Mapping[str, str] | None = None, first_on_path: Iterable[str | Path] = ()
) -> dict[str, str]:
    """The environment of a run of tools/aw from home: the names harness.PASSED_ON lists (and LC_*) from this process,
    home's variables over them, first_on_path's folders first on PATH - each a folder of the test's own directory,
    home's parent - the stand-ins next and BROWSER one of them; GIT_CONFIG_NOSYSTEM; then env, a test's own, which
    never sets what HELD names, but to the value HELD_AS gives it, or an XDG_ variable: that would lift a guard
    unsaid."""
    first_on_path = [_own_folder(folder, home.parent) for folder in first_on_path]
    given = dict(env or {})
    held = sorted(
        name for name in given if (name in HELD and given[name] != HELD_AS.get(name)) or name.startswith("XDG_")
    )
    if held:
        pytest.fail(
            f"env= never sets {', '.join(held)}, which would take the kit's home, its stand-ins or git's want of a"
            " system config away: a program of the test's own goes first on PATH by first_on_path=(dir, ...), ahead"
            " of the stand-ins, which it keeps, and the home is home="
        )
    root = stand_ins(home)
    built = {name: value for name, value in os.environ.items() if _passed_on(name)}
    built.update(home_variables(home))
    built["PATH"] = _path(root, first_on_path, os.environ.get("PATH", os.defpath))
    built["BROWSER"] = str(root / ".desktop" / "open")
    built["GIT_CONFIG_NOSYSTEM"] = "1"
    built.update(given)
    return built


def _argv(words: Iterable[str], program: str | Path, cwd: Path, interpreter: Iterable[str] = ()) -> list[str]:
    assert (cwd / program).resolve() == AW.resolve(), f"{program} from {cwd} is not tools/aw"
    return [sys.executable, "-I", *interpreter, str(program), *words]


def _run(
    words: tuple[str, ...],
    *,
    home: Path,
    stdin: int | IO | str,
    env: Mapping[str, str] | None,
    cwd: Path | None,
    program: str | Path,
    timeout: float,
    interpreter: Iterable[str] = (),
    code: str | None = None,
    first_on_path: Iterable[str | Path] = (),
    argv: list[str] | None = None,
    data_home: str | None = None,
) -> subprocess.CompletedProcess[str]:
    assert stdin is not None, "a run of tools/aw never reads this terminal: give it /dev/null, a file or its text"
    where = own_start(Path(cwd) if cwd is not None else home, home, argv or words)
    env_of_run = environment(home, env, first_on_path)
    if data_home is not None:
        # run_launcher's one leave, a relative XDG_DATA_HOME: a folder under each program's own working folder.
        assert data_home and not os.path.isabs(data_home), "data_home is a relative XDG_DATA_HOME, never another"
        env_of_run["XDG_DATA_HOME"] = data_home
    # argv given is run_launcher's: the launcher, which runs tools/aw.
    if argv is None and code is not None:
        # python runs code (-c) in tools/aw's place: imports_of's one module.
        argv = [sys.executable, "-I", *interpreter, "-c", code]
    elif argv is None:
        argv = _vault_s_own(words, _argv(words, program, where, interpreter), interpreter, home, env, env_of_run)
    text = stdin if isinstance(stdin, str) else None
    process = subprocess.Popen(
        argv,
        cwd=where,
        env=env_of_run,
        stdin=subprocess.PIPE if text is not None else stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        # A group of its own, so that a run cut short ends with what it started.
        process_group=0,
    )
    try:
        stdout, stderr = process.communicate(text, timeout=timeout)
    except subprocess.TimeoutExpired:
        harness._end(process)
        pytest.fail(f"tools/aw did not finish within {timeout} seconds")
    except BaseException:
        harness._end(process)
        raise
    harness._fail_if_the_desktop_was_reached(stand_ins(home))
    return subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)


def run_aw(
    *words: str,
    home: Path,
    stdin: int | IO | str = subprocess.DEVNULL,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    program: str | Path = AW,
    timeout: float = 60,
    first_on_path: Iterable[str | Path] = (),
    layer1: Layer1 | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run tools/aw with words from cwd (home unless given) and return its status, stdout and stderr, as text.

    stdin is /dev/null, a file, or text the run is sent; never this terminal. env sets variables over the kit's
    (environment), never PATH, HOME, BROWSER, AGENT_WAREHOUSE_HOME or an XDG_ one; first_on_path puts a test's own
    folders of programs ahead of the stand-ins, which stay. program is tools/aw by its absolute path, unless a test
    names it as typed from cwd ("tools/aw" from the checkout); it is never another program. A run that outlives timeout
    seconds fails the test, ended whole, and one that reached a stand-in fails it once it ends. With layer1, its system
    play and layer 1's connection are the test's, as aw_at_a_terminal's (Layer1, SWAPPED).
    """
    argv = None
    if layer1 is not None:
        argv = _swapped(layer1, _argv(words, program, own_start(Path(cwd) if cwd is not None else home, home, words)))
    return _run(
        words,
        home=home,
        stdin=stdin,
        env=env,
        cwd=cwd,
        program=program,
        timeout=timeout,
        first_on_path=first_on_path,
        argv=argv,
    )


def run_launcher(
    *words: str,
    home: Path,
    launcher: str | Path = LAUNCHER,
    stdin: int | IO | str = subprocess.DEVNULL,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    timeout: float = 120,
    first_on_path: Iterable[str | Path] = (),
    data_home: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the launcher with words from cwd (home unless given), by its path as a person runs it, and return its
    status, stdout and stderr, as text: run_aw's environment (env and first_on_path as run_aw takes them), PYTHON the
    suite's own Python unless env names another. data_home is the one XDG_ variable a test may give, and only
    relative, which names a folder under each program's working folder, never the developer's: for the launcher's
    case of a relative XDG_DATA_HOME, whose environment is the checkout's, never the working folder's (H18).

    launcher is this checkout's, a link to it, or a copy of it byte for byte in a checkout a test made: never another
    program. This checkout's is never asked to install (--install-env, install --lock), and always runs with the
    suite's own Python as PYTHON, a virtualenv, so that it never makes an environment or puts a git hook here: a test
    that installs makes a checkout of its own."""
    path = Path(launcher) if Path(launcher).is_absolute() else (cwd or home) / launcher
    assert path.read_bytes() == LAUNCHER.read_bytes(), f"{launcher} is not the launcher"
    given = {"PYTHON": sys.executable, **(env or {})}
    if path.resolve() == LAUNCHER.resolve():
        assert words[:1] != ("--install-env",) and words[:2] != ("install", "--lock"), "this checkout never installs"
        assert given["PYTHON"] == sys.executable, "this checkout's launcher runs the suite's own environment"
    return _run(
        words,
        home=home,
        stdin=stdin,
        env=given,
        cwd=cwd,
        program=AW,
        timeout=timeout,
        first_on_path=first_on_path,
        argv=[str(launcher), *words],
        data_home=data_home,
    )


def on_path(home: Path, launcher: Path = LAUNCHER) -> Path:
    """A folder of the test's own directory, for first_on_path, whose aw is a link to launcher: aw on PATH is that
    launcher, so the program a run of it says is aw, as for a person who linked it there."""
    folder = home.parent / "aw-on-path"
    folder.mkdir(exist_ok=True)
    link = folder / "aw"
    if not link.is_symlink():
        link.symlink_to(launcher)
    return folder


# A session leader of the kit's own at the pseudo-terminal, for aw_at_a_terminal's background: the program and its words
# in a process group of their own, never the terminal's foreground, as a shell's `aw init &` starts them; waited for to
# their end or to a stop (WUNTRACED), which the leader says on one line (STOPPED) and ends, the group killed, since a
# stopped run would wait there till a person brought it to the foreground. Its status is the run's.
BACKGROUND = r"""
import os, signal, sys
child = os.fork()
if child == 0:
    try:
        os.setpgid(0, 0)
        os.execv(sys.argv[1], sys.argv[1:])
    finally:
        os._exit(127)
try:
    os.setpgid(child, child)
except OSError:
    pass
_, status = os.waitpid(child, os.WUNTRACED)
if os.WIFSTOPPED(status):
    print(f"aw_kit: the run in the background was stopped by signal {os.WSTOPSIG(status)}", flush=True)
    os.killpg(child, signal.SIGKILL)
    os.waitpid(child, 0)
    sys.exit(125)
code = os.waitstatus_to_exitcode(status)
sys.exit(code if code >= 0 else 128 - code)
"""
STOPPED = re.compile(rb"aw_kit: the run in the background was stopped by signal (\d+)")
# tools/aw run with its system play swapped, layer 2's steps none, and layer 1 handed F3's test-only local connection
# (Layer1): the words after the given JSON are tools/aw's path and its own, which it is run with, as itself, once the
# three are patched in.
SWAPPED = r"""
import json, runpy, sys
from pathlib import Path

given, program = json.loads(sys.argv[1]), sys.argv[2]
lib = str(Path(program).resolve().parents[1] / "lib")
sys.path.insert(0, lib)
import claude_vm

claude_vm.own(lib)
from claude_vm.engine import configure
from claude_vm.guest import layer1, system

play = Path(given["play"])
system.PLAY = play
configure.layer_2 = lambda part: ()
layer1.PLAY_NAMES = {**layer1.PLAY_NAMES, play: system.NAMES}


def swapped(real):
    async def run(job, target, play, variables_file=None, **more):
        assert "test_connection" not in more and "test_collections" not in more, more
        more["test_connection"] = given["connections"][target.identity]
        return await real(job, target, play, variables_file, **more)

    return run


layer1.run, layer1.check = swapped(layer1.run), swapped(layer1.check)
if given["markers"]:
    from claude_vm.guest import marker

    def stood(real, changes):
        async def verb(job, target, *args, **more):
            more.update(stand_in=tuple(given["markers"][target.identity]), python="python3")
            if changes:
                more["become_exe"] = "sudo"
            return await real(job, target, *args, **more)

        return verb

    marker.read, marker.write = stood(marker.read, False), stood(marker.write, True)
    marker.remove = stood(marker.remove, True)
    from claude_vm.guest import runlock

    def lock_stood(real):
        async def take(job, target, **more):
            root = Path(given["markers"][target.identity][0])
            for folder in (root, root / "run"):
                folder.mkdir(mode=0o755, parents=True, exist_ok=True)
                folder.chmod(0o755)
            return await stood(real, False)(job, target, **{**more, "become_exe": "sudo-for-lock"})

        return take

    # Each marker's machine's run lock taken there too, by the folder that stands for its / (card L20e).
    runlock.take = lock_stood(runlock.take)
    based = stood(marker.base, False)

    async def base(job, target, *args, **more):
        found = await based(job, target, *args, **more)
        if isinstance(found, marker.Base) and found.machine == "arm64":
            return marker.Base(found.family, "aarch64", found.bits)
        return found

    marker.base = base
for module, values in given.get("patched", {}).items():
    import importlib

    held = importlib.import_module(module)
    for name, value in values.items():
        setattr(held, name, value)
sys.argv = sys.argv[2:]
runpy.run_path(program, run_name="__main__")
"""


# tools/aw run with vault_verb.SHM the folder given first, the kit's shm: the words after it are tools/aw's path and its
# own, which it is run with, as itself, once SHM is patched in, as SWAPPED patches its three.
OWN_SHM = r"""
import runpy, sys
from pathlib import Path

shm, program = sys.argv[1], sys.argv[2]
lib = str(Path(program).resolve().parents[1] / "lib")
sys.path.insert(0, lib)
import claude_vm

claude_vm.own(lib)
from claude_vm.fleet import vault_verb

vault_verb.SHM = shm
sys.argv = sys.argv[2:]
runpy.run_path(program, run_name="__main__")
"""


# tools/aw run with fleet/record.py's KNOWN the numbers given first, as JSON, a newer program's, and vault_verb.SHM the
# folder given next, the kit's shm: the words after them are tools/aw's path and its own, which it is run with, as
# itself, once both are patched in, as OWN_SHM patches SHM.
KNOWING = r"""
import json, runpy, sys
from pathlib import Path
from types import MappingProxyType

known, shm, program = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3]
lib = str(Path(program).resolve().parents[1] / "lib")
sys.path.insert(0, lib)
import claude_vm

claude_vm.own(lib)
from claude_vm.fleet import record

record.KNOWN = MappingProxyType(known)
from claude_vm.fleet import vault_verb

vault_verb.SHM = shm
sys.argv = sys.argv[3:]
runpy.run_path(program, run_name="__main__")
"""


def run_aw_knowing(
    known: Mapping[str, int], *words: str, home: Path, timeout: float = 60
) -> subprocess.CompletedProcess[str]:
    """Run tools/aw with words from home as run_aw does, as a program whose record.KNOWN is known (KNOWING): a newer
    program's numbers, for the raise of a fleet's record on its first run (tests/unit/test_aw_record_held.py). Its
    SHM and TMPDIR are the kit's own (shm, temporary), as a run of aw vault's is."""
    argv = [sys.executable, "-I", "-c", KNOWING, json.dumps(dict(known)), str(shm(home)), *_argv(words, AW, home)[2:]]
    env = {"TMPDIR": str(temporary(home))}
    return _run(words, home=home, stdin=subprocess.DEVNULL, env=env, cwd=None, program=AW, timeout=timeout, argv=argv)


# tools/aw with one function of the program wrapped to send its own process a signal (run_aw_signalled): as it is
# called; as it returns (module:name:after); at its nth call alone (module:name:call=n); or as it is called, a folder
# made first (module:name:mkdir=folder). A class's function is named Class.name. argv's first two are the function and
# the signal's name, then tools/aw and its words.
SIGNALLED = r"""
import importlib, inspect, os, runpy, signal, sys
from pathlib import Path

target, name, program = sys.argv[1], sys.argv[2], sys.argv[3]
lib = str(Path(program).resolve().parents[1] / "lib")
sys.path.insert(0, lib)
import claude_vm

claude_vm.own(lib)
module, dotted, *rest = target.split(":", 2)
when = rest[0] if rest else ""
held = importlib.import_module(module)
*owners, function = dotted.split(".")
for owner in owners:
    held = getattr(held, owner)
original, calls = getattr(held, function), []


def sent():
    if when.startswith("mkdir="):
        os.mkdir(when.removeprefix("mkdir="))
    os.kill(os.getpid(), getattr(signal, name))


if inspect.iscoroutinefunction(original):
    async def wrapped(*args, **kwargs):
        sent()
        return await original(*args, **kwargs)
elif when == "after":
    def wrapped(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        finally:
            sent()
elif when.startswith("call="):
    def wrapped(*args, **kwargs):
        calls.append(None)
        if len(calls) == int(when.removeprefix("call=")):
            sent()
        return original(*args, **kwargs)
else:
    def wrapped(*args, **kwargs):
        sent()
        return original(*args, **kwargs)
setattr(held, function, wrapped)
sys.argv = sys.argv[3:]
runpy.run_path(program, run_name="__main__")
"""


def run_aw_signalled(
    at: str, stop: str, *words: str, home: Path, timeout: float = 60, first_on_path: Iterable[str | Path] = ()
) -> subprocess.CompletedProcess[str]:
    """Run tools/aw with words from home as run_aw does, with the program's function at wrapped to send its own
    process the signal stop at the point SIGNALLED names: a signal at an exact point of a run, for init --import's
    tests (tests/unit/test_aw_fleet_import.py)."""
    argv = [sys.executable, "-I", "-c", SIGNALLED, at, stop, *_argv(words, AW, home)[2:]]
    return _run(
        words,
        home=home,
        stdin=subprocess.DEVNULL,
        env=None,
        cwd=None,
        program=AW,
        timeout=timeout,
        argv=argv,
        first_on_path=first_on_path,
    )


def _vault_s_own(
    words: Iterable[str],
    argv: list[str],
    interpreter: Iterable[str],
    home: Path,
    env: Mapping[str, str] | None,
    built: dict[str, str],
) -> list[str]:
    """argv, tools/aw's (_argv), of a run of aw vault from home with the places its sweep looks in the test's own: its
    SHM the kit's shm (OWN_SHM), and in built its TMPDIR the kit's temporary where the test's env gives none; any other
    run's argv as it is."""
    if next((word for word in words if not word.startswith("-")), None) != "vault":
        return argv
    if "TMPDIR" not in (env or {}):
        built["TMPDIR"] = str(temporary(home))
    interpreter = list(interpreter)
    return [sys.executable, "-I", *interpreter, "-c", OWN_SHM, str(shm(home)), *argv[2 + len(interpreter) :]]


def nested_aw(*words: str, home: Path, layer1: Layer1 | None = None) -> list[str]:
    """tools/aw's argv with words, for a program of the test's own (a stand-in editor, say) to start inside a run the
    kit started from home, whose environment it inherits, TMPDIR among it: a run of aw vault's with its SHM the kit's
    shm (OWN_SHM), as run_aw starts one; with layer1, its play swapped, as run_aw(layer1=) starts one."""
    if layer1 is not None:
        return _swapped(layer1, _argv(words, AW, home))
    return _vault_s_own(words, _argv(words, AW, home), (), home, None, {})


def agents_server(home: Path, first_on_path: Iterable[str | Path] = ()) -> tuple[list[str], dict[str, str]]:
    """The agents' server's argv, as aw mcp registers it, and its environment, for a client of its own: its program
    tools/aw and its fleet home's. The PATH, folders and BROWSER it hands a run are environment's, as run_aw's are."""
    env = environment(home, first_on_path=first_on_path)
    fleet = paths.home(harness.REPO, env)
    given = {
        "checkout": harness.REPO,
        "python": sys.executable,
        "path": env["PATH"],
        "home": env["HOME"],
        "data-home": env["XDG_DATA_HOME"],
        "browser": env["BROWSER"],
        "program": AW,
        "fleet-home": fleet.root,
        "state": fleet.state,
        "config-home": env["XDG_CONFIG_HOME"],
        "state-home": env["XDG_STATE_HOME"],
    }
    server = str(harness.REPO / "tools" / "mcp")
    return [sys.executable, "-I", server, *(f"--{name}={value}" for name, value in given.items())], env


@dataclasses.dataclass(frozen=True)
class Layer1:
    """Layer 1 as a run of aw_at_a_terminal takes it: play, a play of the test's own in its own folder, in the system
    play's place, and by each machine's identity the host variables of F3's test-only local connection on it
    (aw_machine.layer1_host); markers, each machine's folder that stands for /, and patched, each module's values set.
    The real roles converge only in molecule/system/, never here."""

    play: Path
    connections: Mapping[str, Mapping[str, object]]
    markers: Mapping[str, Sequence[object]] = dataclasses.field(default_factory=dict)
    patched: Mapping[str, Mapping[str, object]] = dataclasses.field(default_factory=dict)


def _swapped(layer1: Layer1, argv: list[str]) -> list[str]:
    """argv, tools/aw's (_argv), run under SWAPPED with layer1's play, connections and markers."""
    given = {
        "play": str(layer1.play),
        "connections": {key: dict(value) for key, value in layer1.connections.items()},
        "markers": {key: list(value) for key, value in layer1.markers.items()},
        "patched": {key: dict(value) for key, value in layer1.patched.items()},
    }
    return [sys.executable, "-I", "-c", SWAPPED, json.dumps(given), *argv[2:]]


def aw_at_a_terminal(
    *words: str,
    home: Path,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    first_on_path: Iterable[str | Path] = (),
    background: bool = False,
    layer1: Layer1 | None = None,
    **terminal,
) -> tuple[int, bytes]:
    """Run tools/aw with words at a pseudo-terminal of its own, from cwd (home unless given), in run_aw's environment
    (env and first_on_path as run_aw takes them); its status and every byte it wrote. terminal goes to
    harness._at_a_pseudo_terminal: the window's size, what to type (act), the timeout, the poll and what to explain of a
    run that hung. With background, the run is in a process group of its own, never the terminal's foreground, under a
    session leader of the kit's own (BACKGROUND): one the terminal stops (SIGTTOU, SIGTTIN) is ended, and fails the
    test. With layer1, its system play and layer 1's connection are the test's (Layer1, SWAPPED). One that reached a
    stand-in fails the test."""
    where = own_start(Path(cwd) if cwd is not None else home, home, words)
    built = environment(home, env, first_on_path)
    argv = _argv(words, AW, where)
    if layer1 is not None:
        argv = _swapped(layer1, argv)
    else:
        argv = _vault_s_own(words, argv, (), home, env, built)
    if background:
        argv = [sys.executable, "-I", "-c", BACKGROUND, *argv]
    rc, output = harness._at_a_pseudo_terminal(argv, where, built, **terminal)
    harness._fail_if_the_desktop_was_reached(stand_ins(home))
    stopped = STOPPED.search(output) if background else None
    if stopped is not None:
        said = output.decode(errors="replace")
        pytest.fail(f"the run in the background was stopped by the terminal, signal {int(stopped.group(1))}:\n{said}")
    return rc, output


def imports_of(
    *words: str,
    home: Path,
    env: Mapping[str, str] | None = None,
    module: str | None = None,
    first_on_path: Iterable[str | Path] = (),
) -> frozenset[str]:
    """Every module a run of tools/aw with words loaded, by its dotted name, from python's -X importtime: the
    interpreter's own start among them. Whatever the run's status; env and first_on_path as run_aw takes them. A list
    without the program's entry read nothing, and fails the test.

    With module, a dotted name and no words: every module that `python -I -X importtime -c "import <module>"` loaded,
    with this checkout's lib/ first on its path, in the same environment; the interpreter's start among them, so a
    test that wants what the module alone adds takes away what importing its package loaded. A name that is not a
    dotted name of identifiers, an import that failed, or a list without the module fails the test."""
    code, entry = None, ENTRY
    if module is not None:
        if words or not MODULE.fullmatch(module):
            pytest.fail(f"imports_of takes one module by its dotted name, and no words with it: {module!r}, {words!r}")
        code, entry = f"import sys; sys.path.insert(0, {str(harness.REPO / 'lib')!r}); import {module}", module
    result = _run(
        words,
        home=home,
        stdin=subprocess.DEVNULL,
        env=env,
        cwd=None,
        program=AW,
        timeout=60,
        interpreter=("-X", "importtime"),
        code=code,
        first_on_path=first_on_path,
    )
    if code is not None and result.returncode != 0:
        pytest.fail(f"importing {module} failed:\n{result.stderr}")
    loaded = frozenset(
        line.rsplit("|", 1)[1].strip()
        for line in result.stderr.splitlines()
        if line.startswith("import time:") and line.count("|") == 2 and not line.endswith("| imported package")
    )
    if entry not in loaded:
        pytest.fail(f"-X importtime named no {entry}, so nothing was read of what the run loaded:\n{result.stderr}")
    return loaded


def _files(path: Path) -> Iterator[Path]:
    """path, or every file under it, as a walk finds them: no link followed."""
    if path.is_file() and not path.is_symlink():
        yield path
    elif path.is_dir() and not path.is_symlink():
        for root, _, files in os.walk(path):
            for name in sorted(files):
                file = Path(root) / name
                if file.is_file() and not file.is_symlink():
                    yield file


def searched_for(secrets: Iterable[str | bytes | Secret], *paths: Path) -> list[tuple[Path, str | bytes | Secret]]:
    """Each file under paths - a file, or a folder read whole, no link followed - that holds one of secrets, with the
    secret it holds: an empty list where none does. A canary, never a search that passes for having read nothing: no
    secret to look for, or a path that gave no byte to read - not there, empty, or a folder of empty files - fails the
    test."""
    needles = []
    for secret in secrets:
        value = secret.reveal() if isinstance(secret, Secret) else secret
        needles.append((secret, value.encode() if isinstance(value, str) else bytes(value)))
    if not needles or not all(needle for _, needle in needles):
        pytest.fail("a search needs at least one secret to look for, and none of them empty")
    if not paths:
        pytest.fail("a search needs somewhere to look")
    found = []
    for path in paths:
        read = 0
        for file in _files(Path(path)):
            data = file.read_bytes()
            read += len(data)
            found += [(file, secret) for secret, needle in needles if needle in data]
        if not read:
            pytest.fail(f"searched nothing: no byte to read at {path}")
    return found


def owned_as_recorded(config):
    """The Owned of the VM whose configuration a test read (an answers.VmConfig, as the client's read or answers.config
    of the root token's gives it), as though its notes held its own record of this engine's - kind vm, its own UUID,
    finished - whatever they hold: for the tests of what the client's writes and the record's writer send, whose VMs
    hold no record. Whether a member is the fleet's is the one check's (tests/unit/test_aw_ownership.py,
    test_aw_fleet.py), which reads the record a reader read. The one place outside pve/ownership.py's Member.read that
    marks a Member read, which test_aw_ownership.py's scan allows by its name: every other test owns through a read."""
    from claude_vm.pve import answers, ownership

    if not isinstance(config, answers.VmConfig):
        raise TypeError("owned_as_recorded takes a VM's configuration as read, an answers.VmConfig")
    member = ownership.Member(
        config.name,
        config.node,
        config.vmid,
        uuid=config.identity,
        digest=config.digest,
        recorded="vm",
        record_uuid=config.identity,
        stage="finished",
    )
    object.__setattr__(member, "_read", True)
    return ownership.owned(member)


# What ctrl_c_as_the_read_begins says of a read that returned before its Ctrl-C was due.
RETURNED_FIRST = "returned before the Ctrl-C was due"


def ctrl_c_as_the_read_begins(read: Callable[[IO[str]], object], after: float = 0.05) -> tuple[object, bool | str]:
    """read(stdin) with stdin (sys.stdin too) a pseudo-terminal's, a SIGINT at Python's own handler sent to another
    thread `after` s once the question's own wait is called (tui/typed.py's select, or stdin's readline), so that it is
    due and nothing interrupts the wait (review/code/C53.md 1, C54-C55.md 1 and 3): what read returned, or
    KeyboardInterrupt, and whether it waited for an Enter typed after 5 s; RETURNED_FIRST where none was sent."""
    import select

    from claude_vm.tui import typed as tui_typed

    called, ended, turn = threading.Event(), threading.Event(), threading.Lock()
    sent: list[bool] = []
    entered: list[bool] = []
    master, slave = os.openpty()
    streams: list[IO[str]] = []

    def hook(frame: types.FrameType, event: str, arg: object) -> None:
        if event != "c_call":
            return
        if (arg is select.select and frame.f_code is tui_typed.line.__code__) or (
            getattr(arg, "__name__", "") == "readline" and any(getattr(arg, "__self__", None) is s for s in streams)
        ):
            called.set()

    def interrupt_once_called() -> None:
        if not called.wait(10):
            return
        ended.wait(after)
        with turn:
            if ended.is_set():
                return
            sent.append(True)
            signal.pthread_kill(threading.get_ident(), signal.SIGINT)
        if not ended.wait(5):
            entered.append(True)
            os.write(master, b"\n")

    got: object = None
    try:
        with open(slave, encoding="utf-8") as stdin:
            streams.append(stdin)
            found, given = signal.signal(signal.SIGINT, signal.default_int_handler), sys.stdin
            helper = threading.Thread(target=interrupt_once_called)
            helper.start()
            try:
                sys.stdin = stdin
                sys.setprofile(hook)
                try:
                    got = read(stdin)
                finally:
                    sys.setprofile(None)
                    with turn:
                        ended.set()
            except KeyboardInterrupt:
                got = KeyboardInterrupt
            finally:
                ended.set()
                called.set()
                sys.stdin = given
                signal.signal(signal.SIGINT, found)
                helper.join()
    finally:
        os.close(master)
    return got, (entered == [True]) if sent else RETURNED_FIRST
