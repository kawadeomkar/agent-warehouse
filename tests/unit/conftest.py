"""Shared fixtures for testing custom Ansible modules without a live API."""

from __future__ import annotations

import atexit
import contextlib
import functools
import inspect
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import ansible.module_utils
import interrupts
import pytest
from ansible.module_utils import basic
from ansible.module_utils.testing import patch_module_args
from hypothesis import settings
from hypothesis.configuration import set_hypothesis_home_dir

from claude_vm.fleet import paths

# Every property draws the same examples on every run, a developer's and CI's, keeps none between runs, and has no
# deadline, which a loaded worker would miss (.claude/rules/tests.md). What Hypothesis writes whatever the database
# (its cache of a module's constants, with their paths, and its charmap) goes in a folder of this process's, removed
# when it ends: never .hypothesis/ in the checkout.
settings.register_profile("aw", derandomize=True, database=None, deadline=None)
settings.load_profile("aw")
HYPOTHESIS_HOME = tempfile.mkdtemp(prefix="aw-hypothesis-")
set_hypothesis_home_dir(HYPOTHESIS_HOME)
atexit.register(shutil.rmtree, HYPOTHESIS_HOME, ignore_errors=True)

ROOT = Path(__file__).resolve().parents[2]
# The new engine's test kit, whose fixture `home` every test may ask for (tests/unit/aw_kit.py), and the oracle that
# holds the Proxmox client's requests to Proxmox VE 9.2's schema where its extract is made (tests/unit/pve_schema.py).
pytest_plugins = ("aw_kit", "pve_schema")
# The new engine's tests, the add-on's (test_control_*.py) among them: every test of a file named so, which `just test
# engine` runs alone (-m engine).
ENGINE_FILES = ("test_aw_", "test_control_")
# The tests outside the engine's that read the tree, whose result a new file or a changed page can change, marked
# `tree`: `just test --short` runs them beside the engine's (-m "engine or tree"), for a change that touches no file of
# main's but CLAUDE.md, .claude/rules/, docs/ and zensical.toml (docs/architecture/testing.md §11.1). Each a file, every
# test of it, or a file and a test's name, every case of that test. Found by planting the faults such a change can make
# and running the whole suite over them once, and by reading which of today's tests read a file only the new engine's
# branch has (the launcher aw): test_aw_guards.py's FOUND holds what each fault failed, and what reading found, and each
# entry here to one of them. A test of today's that a short-set change broke all the same joins it, and FOUND with it. A
# set literal: test_aw_guards.py reads it with ast.literal_eval.
TREE = {
    "test_anchors.py",
    "test_ci.py",
    "test_claude_vm.py",
    "test_commands.py",
    # Every tracked file, for the live output's variable: a new module of the engine's could name it.
    "test_test_live.py::test_no_other_test_or_scenario_draws_a_run",
    "test_docs.py",
    # The engine's list of what it writes on the computer, the table of verbs and the settings table, as the cutover's
    # readers of tools/docs.py render them.
    "test_docs_table.py",
    "test_gathered_facts.py",
    # Every file of tests/unit/, for a golden template turned on.
    "test_golden.py::test_golden_templates_stay_off_wherever_a_test_or_the_vagrantfile_runs_a_deploy",
    # The launcher at the checkout's top, aw, names the managed Python the justfile and CI's setup do.
    "test_justfile.py::test_the_managed_python_is_one_version",
    # The key files, and the new engine's table of them, lib/claude_vm/vendors/keys.py.
    "test_pins.py",
    "test_shards.py",
    "test_tracked_files.py",
}
# What the helper's modules share, for the tests that load one by its path: guest/bundle.py packs it under
# ansible.module_utils, which nothing in this process puts on that package's path.
ansible.module_utils.__path__.append(str(ROOT / "lib" / "claude_vm" / "guest" / "helper"))
# The Galaxy collections every Ansible a test starts reads: this checkout's own, as every recipe points Ansible at
# them (tools/env-run --collections). just test exports the same; one set by hand is kept.
os.environ.setdefault(
    "ANSIBLE_COLLECTIONS_PATH",
    subprocess.run(
        [str(ROOT / "tools" / "env-run"), "--collections"], capture_output=True, text=True, check=True
    ).stdout.strip(),
)


class AnsibleExitJson(Exception):
    """Raised instead of sys.exit() when a module calls exit_json."""


class AnsibleFailJson(Exception):
    """Raised instead of sys.exit() when a module calls fail_json."""


def _exit_json(*args, **kwargs):
    kwargs.setdefault("changed", False)
    raise AnsibleExitJson(kwargs)


def _fail_json(*args, **kwargs):
    kwargs["failed"] = True
    raise AnsibleFailJson(kwargs)


@pytest.fixture
def patch_module(monkeypatch):
    """Make AnsibleModule raise instead of exiting so tests can inspect results."""
    monkeypatch.setattr(basic.AnsibleModule, "exit_json", _exit_json)
    monkeypatch.setattr(basic.AnsibleModule, "fail_json", _fail_json)


def run_main(main, args):
    """Run a module's main() with the given args; return its exit_json payload."""
    with patch_module_args(args), pytest.raises(AnsibleExitJson) as exc:
        main()
    return exc.value.args[0]


def fail_main(main, args):
    """Run a module's main() with the given args; return its fail_json payload."""
    with patch_module_args(args), pytest.raises(AnsibleFailJson) as exc:
        main()
    return exc.value.args[0]


# Each test's serial duration, by node ID, that --shard balances by; a test it lacks counts as the mean.
DURATIONS = ROOT / "tests" / "unit" / "durations.json"


# The developer's own fleet folders, as the run found them, and what of them a test made, changed or removed; and the
# directory of the session's own that AGENT_WAREHOUSE_HOME names before a test's own does (docs/development/testing.md).
DEVELOPERS = pytest.StashKey[tuple]()
TOUCHED = pytest.StashKey[list]()
SESSION_HOME = pytest.StashKey[str]()


# The names the session watches at the top of a folder of the developer's: every name paths owns, and the names
# beneath the state folder, which are at the top of the installed program's state folder (WHOLE); in the installed
# program's data folder, its releases and the link current as well (INSTALLED). In a checkout's own .aw/, its fleet's
# files, client.yml and the key alone (CHECKOUT). No state folder, the installed program's nor a checkout's: the
# developer's own aw writes its jobs, locks and logs there while a suite runs, and it can be made again
# (review/code/D1.md, finding 11, decided by H14).
WHOLE = (*paths.OWN, *paths.BENEATH_STATE)
INSTALLED = (*WHOLE, paths.RELEASES, paths.CURRENT)
CHECKOUT = tuple(name for name in paths.OWN if name != paths.STATE)


def footprint(watched) -> dict[str, tuple]:
    """watched maps each folder to the names watched there: each of those names in its folder, and everything beneath
    one that is a folder, as lstat sees it, so that a name made, changed or removed shows as a difference. Nothing
    else there is looked at (a sign-in on a machine the product configured writes the names
    paths.RESERVED_ON_A_MACHINE reserves into the same folder), and no file is opened: the key file is the
    developer's secret."""
    found = {}
    for top in (Path(folder) / name for folder, names in watched.items() for name in names):
        beneath = [Path(root) / entry for root, dirs, files in os.walk(top) for entry in (*dirs, *files)]
        for path in (top, *beneath):
            try:
                seen = os.lstat(path)
            except FileNotFoundError:
                continue
            found[str(path)] = (seen.st_mode, seen.st_size, seen.st_mtime_ns, seen.st_ctime_ns, seen.st_ino)
    return found


def _main_worktree(root: Path) -> Path | None:
    """The main worktree of the checkout at root, which differs from it where the suite runs from another worktree:
    the folder of git's common directory. None where git cannot say."""
    try:
        found = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            env={name: value for name, value in os.environ.items() if not name.startswith("GIT_")},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    common = Path(found.stdout.strip())
    return common.parent if found.returncode == 0 and common.is_absolute() and common.name == ".git" else None


def developers_folders(environ, root: Path = ROOT) -> dict[Path, tuple[str, ...]]:
    """The developer's own fleet folders, which no test touches, each with the names watched there: the installed
    program's config and data folders (agent-warehouse/ in each) whole, this checkout's .aw/ and the main worktree's,
    and the folder AGENT_WAREHOUSE_HOME names where the developer exported it, but for their state folders, which the
    developer's own runs write while a suite runs (review/code/D1.md, finding 11, decided by H14). Each by its name
    alone: no file of theirs is opened, so no fleet_home is followed."""
    config, _, data = paths.installed(environ)
    watched = {config: WHOLE, data: INSTALLED, root / paths.CHECKOUT_HOME: CHECKOUT}
    main = _main_worktree(root)
    if main is not None:
        watched[main / paths.CHECKOUT_HOME] = CHECKOUT
    if environ.get(paths.VARIABLE):
        try:
            watched.setdefault(paths.home(root, environ).root, CHECKOUT)
        except paths.Refused:
            pass  # A home paths refuses is one the new engine never writes in.
    return watched


def watch_the_developers_folders(config, environ, root: Path = ROOT) -> None:
    """Read the developer's fleet folders (developers_folders) before any test runs, with what environ exported: once,
    in the process that ends the session, never in an xdist worker."""
    if not hasattr(config, "workerinput"):
        folders = developers_folders(environ, root)
        config.stash[DEVELOPERS] = (folders, footprint(folders))


def pytest_configure(config):
    config.addinivalue_line("markers", "trial: a trial of the runs layer with real children, run only with --trials")
    # A kill or a hangup ends this process as Ctrl-C would, in the controller and in every worker: the test running
    # gets a KeyboardInterrupt, its run and everything under it ended by the harness on the way out, where the default
    # ended the process at once and left them (tests/unit/interrupts.py).
    interrupts.install()
    # First, while AGENT_WAREHOUSE_HOME is still what the developer exported: a folder of theirs to watch.
    watch_the_developers_folders(config, os.environ)
    # Before a test's own directory (aw_home), what runs first - a module's playbook run, made once for its tests -
    # gets a directory of the session's own, never the developer's fleet, whatever their shell exported.
    config.stash[SESSION_HOME] = os.environ[paths.VARIABLE] = tempfile.mkdtemp(prefix="aw-home-")


def pytest_unconfigure(config):
    shutil.rmtree(config.stash.get(SESSION_HOME, ""), ignore_errors=True)


def pytest_sessionfinish(session, exitstatus):
    """Fail the session if a test made, changed or removed a name the new engine owns in the developer's folders."""
    watched = session.config.stash.get(DEVELOPERS, None)
    if watched is None:
        return
    folders, before = watched
    after = footprint(folders)
    touched = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
    if touched:
        session.config.stash[TOUCHED] = touched
        if session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    touched = config.stash.get(TOUCHED, [])
    if touched:
        terminalreporter.section("the developer's fleet folders", red=True)
        terminalreporter.line("A test made, changed or removed these, where the tests never reach (fleet/paths.py):")
        for path in touched:
            terminalreporter.line(f"  {path}")


@pytest.fixture(autouse=True)
def aw_home(tmp_path) -> Iterator[Path]:
    """AGENT_WAREHOUSE_HOME in this test's own directory, which nothing here makes: the new engine's fleet, its state
    and its key are there and never the developer's, and the harness passes it on to every run (PASSED_ON). Function
    scoped, as a session-scoped autouse fixture would join every test to one xdist group (_shared). Set by a
    MonkeyPatch of its own, undone at its own teardown: a test's monkeypatch.undo() never puts the developer's back."""
    home = tmp_path / "aw-home"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(paths.VARIABLE, str(home))
        yield home


class _Kept(dict):
    """runs/job.py's _HELD, which keeps each lock's file by its identity as it is taken (made): a job's folder a test
    moves, or its home renamed, leaves the descriptor its lock's all the same."""

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.made: dict[str, tuple[int, int] | None] = {}

    def __setitem__(self, key: str, held: int) -> None:
        try:
            found = os.fstat(held)
            self.made[key] = found.st_dev, found.st_ino
        except OSError:
            self.made[key] = None
        super().__setitem__(key, held)

    def __delitem__(self, key: str) -> None:
        self.made.pop(key, None)
        super().__delitem__(key)


def _locks_now() -> tuple[set[str], set[str], set[int]]:
    from claude_vm.runs import job as jobs
    from claude_vm.runs import locks

    if not isinstance(jobs._HELD, _Kept):
        jobs._HELD = _Kept(jobs._HELD)
    return set(jobs._HELD), set(locks._TAKEN), set(locks._IN_BLOCKS)


def _same(held: int, identity: tuple[int, int] | None) -> bool:
    with contextlib.suppress(OSError):
        found = os.fstat(held)
        return identity == (found.st_dev, found.st_ino)
    return False


def _let_go(before: tuple[set[str], set[str], set[int]]) -> list[str]:
    """Each lock held now that was not before, forgotten, and closed where its number is still that lock's file: the
    name of each whose number the test closed, which may be another's now."""
    from claude_vm.runs import job as jobs
    from claude_vm.runs import locks

    held, taken, blocks = _locks_now()
    closed = []
    for key in held - before[0]:
        number, identity = jobs._HELD.pop(key), jobs._HELD.made.pop(key, None)
        if _same(number, identity):
            os.close(number)
        else:
            closed.append(f"job {os.path.basename(key)}'s lock, at {number}")
    numbers = [(number, name) for key in taken - before[1] for name, number, _ in locks._TAKEN.pop(key)]
    numbers += [(number, locks._IN_BLOCKS.pop(number)) for number in blocks - before[2]]
    for number, name in numbers:
        identity = next((key for key, (each, _) in locks._HOLDING.items() if each == number), None)
        if _same(number, identity):
            locks._close(number)
        else:
            locks._HOLDING.pop(identity, None)
            closed.append(f"the lock of {name}, at {number}")
    return closed


@pytest.fixture(autouse=True)
def no_lock_left(request) -> Iterator[None]:
    """A job's or a run's lock a test's in-process run took and still holds, let go at the test's end as its process's
    end would let it go: forgotten by runs/job.py's _HELD (or runs/locks.py's) and closed. Each later spawn of the
    worker fstat's every descriptor those name (children._refuse_locks), so a number left there and closed by a later
    test, by any spelling, failed every spawn after it "Bad file descriptor" (review 629, card A66). A lock whose number
    the test closed itself, which another may hold by then, is forgotten and not closed, and fails the test. Function
    scoped, as aw_home is."""
    before = _locks_now()
    yield
    closed = _let_go(before)
    if closed:
        pytest.fail(f"closed under its holder, its number perhaps another's now: {'; '.join(closed)}", pytrace=False)


# How long a draining change of a terminal's settings waits, in a test of this process's own, for another thread to read
# what its pseudo-terminal's master holds unread (drainwatch).
DRAIN_GRACE = 2.0


@pytest.fixture(autouse=True)
def drainwatch() -> Iterator[list[str]]:
    """A draining change of a terminal's settings (TCSADRAIN, TCSAFLUSH) made in this process at a pseudo-terminal it
    opened, with output its master holds unread and nothing reading it: a failure of the test, on Linux. macOS waits
    there until the master has read everything (ttywait), where Linux returns at once, so such a test hangs on macOS
    alone (#310's hang); here it fails on Linux too. Each master opened during the test (os.openpty, which pty.openpty
    calls) is watched by its terminal's name; at such a change, one still holding output after DRAIN_GRACE - which
    another thread reading it would have taken - is noted, and the test fails at its end. Output macOS makes where Linux
    makes none is made too: the end of input (VEOF) typed at a master while the terminal is canonical and echoes is
    echoed there as ^D on macOS, where Linux echoes nothing, so on Linux that echo is written at the slave (macos_echo).
    Off Linux nothing is noted: FIONREAD on a master there counts what its slave has not read, never the slave's output,
    so it would fail a test that leaves what was typed unread and never see the output it is for. Then, on every
    platform, the hold of a terminal tui/live_region.py keeps for this process, which a region a test started and never
    finished would leave to the next test, given back. Function scoped, as aw_home is, and by a MonkeyPatch of its
    own."""
    import fcntl
    import struct
    import termios
    import threading
    import time

    from claude_vm.tui import live_region

    masters: dict[str, tuple[int, int, int]] = {}  # the terminal's name: its master, by descriptor and identity
    echoed: set[str] = set()  # the terminals given an echo of macOS's own (macos_echo)
    found: list[str] = []
    opened, changed, wrote = os.openpty, termios.tcsetattr, os.write

    def openpty() -> tuple[int, int]:
        master, slave = opened()
        with contextlib.suppress(OSError):
            stat = os.fstat(master)
            masters[os.ttyname(slave)] = (master, stat.st_dev, stat.st_ino)
        return master, slave

    def watched(fd: int) -> str | None:
        """The terminal whose master fd is, still the one opened."""
        for name, (master, dev, ino) in masters.items():
            if master == fd:
                with contextlib.suppress(OSError):
                    stat = os.fstat(fd)
                    if (stat.st_dev, stat.st_ino) == (dev, ino):
                        return name
        return None

    def macos_echo(fd, data):
        """What is typed at a watched master (os.write), with the echo macOS makes there and Linux does not made too, as
        macOS makes it: an end of input typed while the terminal is canonical and echoes - its mode at that moment, read
        before the write, never after, when the program may have read it and put its own mode back - is echoed as ^D
        and two backspaces over it (XNU's ttyinput), written at the slave before what was typed reaches the master,
        so that it comes before anything the program writes once it reads, and the master holds it as it would on
        macOS till it is read. Typed in any other mode (a menu's raw one), nothing."""
        name = watched(fd) if masters else None
        ends = 0
        if name is not None:
            with contextlib.suppress(OSError, termios.error):
                mode = termios.tcgetattr(fd)
                lflag, eof = mode[3], mode[6][termios.VEOF]
                eof = eof if isinstance(eof, bytes) else bytes([eof])
                if eof != b"\0" and lflag & termios.ICANON and lflag & termios.ECHO:
                    ends = bytes(data).count(eof)
        if ends:
            with contextlib.suppress(OSError):
                slave = os.open(name, os.O_WRONLY | os.O_NOCTTY)
                try:
                    wrote(slave, b"^D\b\b" * ends)
                finally:
                    os.close(slave)
                echoed.add(name)
        return wrote(fd, data)

    def unread(name: str) -> int:
        master, dev, ino = masters[name]
        try:
            stat = os.fstat(master)
            if (stat.st_dev, stat.st_ino) != (dev, ino):
                return 0
            return struct.unpack("i", fcntl.ioctl(master, termios.FIONREAD, struct.pack("i", 0)))[0]
        except OSError:
            return 0

    def tcsetattr(fd, when, settings):
        name = None
        if sys.platform == "linux" and when in (termios.TCSADRAIN, termios.TCSAFLUSH) and masters:
            with contextlib.suppress(OSError):
                name = os.ttyname(fd)
        if name in masters and unread(name):
            waited = time.monotonic() + DRAIN_GRACE
            while (left := unread(name)) and time.monotonic() < waited:
                time.sleep(0.02)
            if left:
                kind = "TCSADRAIN" if when == termios.TCSADRAIN else "TCSAFLUSH"
                mac = ", an end of input's echo of macOS's among them" if name in echoed else ""
                found.append(
                    f"a {kind} change of {name}'s settings, in {threading.current_thread().name}, with {left} bytes"
                    f" unread at its master{mac}, and nothing reading them: macOS waits there for good"
                )
        return changed(fd, when, settings)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "openpty", openpty)
        patch.setattr(termios, "tcsetattr", tcsetattr)
        if sys.platform == "linux":
            patch.setattr(os, "write", macos_echo)
        yield found
    hold = live_region._HOLD
    if hold.found is not None and threading.current_thread() is threading.main_thread():
        hold.give_back()
    assert not found, found


def pytest_addoption(parser):
    # Registered only when this conftest is an initial one: `pytest tests/unit`, as just test unit runs it.
    # A bare `pytest --shard` is refused as an unknown option, never run as the whole suite.
    parser.addoption("--shard", metavar="I/N", help="run only the I-th of N shards, each group of tests whole")
    # The trials of the runs layer, marked `trial`, are left out of every run but one given a folder for their findings
    # (tests/unit/test_aw_trials.py; docs/development/testing.md).
    parser.addoption("--trials", metavar="FOLDER", help="run the tests marked trial too, their findings written here")


@functools.cache
def _asks_by_name(function) -> bool:
    """Whether a test function calls request.getfixturevalue; a function whose source cannot be read is taken to."""
    try:
        return "getfixturevalue" in inspect.getsource(function)
    except (OSError, TypeError):
        return True


def _shared(item) -> set[str] | None:
    """This project's module-scoped fixtures item reaches but its module's EACH_WORKER; None when no look can tell.

    A test reaches a fixture through request.getfixturevalue only by a `fixture` parameter naming it, this suite's one
    way; any other call to it leaves what it asks for unknown.
    """
    names = list(item._fixtureinfo.names_closure)
    if _asks_by_name(item.function):
        named = item.callspec.params.get("fixture") if hasattr(item, "callspec") else None
        if not isinstance(named, str):
            return None
        names.append(named)
    each_worker = getattr(item.module, "EACH_WORKER", frozenset())
    manager, found, seen = item.session._fixturemanager, set(), set()
    while names:
        name = names.pop()
        if name in seen:
            continue
        seen.add(name)
        defs = manager.getfixturedefs(name, item)
        if not defs or defs[-1].func.__module__.startswith("_pytest"):
            continue
        if defs[-1].scope != "function" and name not in each_worker:
            found.add(name)
        names.extend(defs[-1].argnames)
    return found


def shard_owners(weight: dict[str, float], count: int) -> dict[str, int]:
    """Each unit's shard, 0 to count - 1, by its weight: the heaviest first, each to the shard that holds least so far
    (the first of those, ties of weight by the unit's name). test_shards.py holds it."""
    loads, owner = [0.0] * count, {}
    for key in sorted(weight, key=lambda key: (-weight[key], key)):
        slot = loads.index(min(loads))
        loads[slot] += weight[key]
        owner[key] = slot
    return owner


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Keep the tests that share a module-scoped fixture on one xdist worker; with --shard, in one shard.

    Such a fixture is a whole playbook run, made once for its module: split across workers or shards, each would make
    it again. The tests that reach one, directly or through the fixtures they ask for, are its group, and two fixtures
    one test reaches are one group, so every run is still made once; the module's other tests go wherever there is
    room. Its whole module was one group until 2026-11, which left a shard's last minutes to one worker. A module with
    a test that asks for a fixture by name any other way than a `fixture` parameter stays whole. A module's
    EACH_WORKER names the fixtures cheap enough to make again on each worker that needs one - a fake server - which
    join nothing. Only this project's fixtures count: pytest's own tmp_path rests on a session-scoped one, made per
    worker anyway. xdist turns the marks into groups from the final items. First, so that pytest's own hook,
    which selects by -m, sees the new engine's tests marked `engine` (every test of a file ENGINE_FILES names) and the
    other tests that read the tree marked `tree` (TREE). Before all of it, the tests marked `trial` are left out
    (deselected), but where --trials names a folder for their findings: no shard, no -m and no gate runs one.
    """
    if not config.getoption("--trials", None):
        trials = [item for item in items if item.get_closest_marker("trial") is not None]
        if trials:
            config.hook.pytest_deselected(items=trials)
            items[:] = [item for item in items if item.get_closest_marker("trial") is None]
    for item in items:
        if item.path.name.startswith(ENGINE_FILES):
            item.add_marker(pytest.mark.engine)
        if {item.path.name, f"{item.path.name}::{getattr(item, 'originalname', item.name)}"} & TREE:
            item.add_marker(pytest.mark.tree)
    reached = {id(item): _shared(item) for item in items}
    whole = {item.module.__name__ for item in items if reached[id(item)] is None}
    parent: dict[str, str] = {}

    def root(key: str) -> str:
        while parent.setdefault(key, key) != key:
            key = parent[key]
        return key

    def keys(item) -> list[str]:
        module = item.module.__name__
        return [module] if module in whole else [f"{module}__{name}" for name in sorted(reached[id(item)])]

    for item in items:
        joined = keys(item)
        for key in joined[1:]:
            parent[root(key)] = root(joined[0])
    units: dict[str, list] = {}
    for item in items:
        group = root(keys(item)[0]) if keys(item) else None
        if group:
            item.add_marker(pytest.mark.xdist_group(group))
        units.setdefault(group or item.nodeid, []).append(item)
    shard = config.getoption("--shard", None)
    if not shard:
        return
    match = re.fullmatch(r"([1-9][0-9]*)/([1-9][0-9]*)", shard)
    if not match or int(match[1]) > int(match[2]):
        raise pytest.UsageError(f"--shard takes I/N, two whole numbers with 1 <= I <= N, not {shard}")
    index, count = int(match[1]), int(match[2])
    durations = json.loads(DURATIONS.read_text()) if DURATIONS.exists() else {}
    mean = statistics.mean(durations.values()) if durations else 1.0
    weight = {key: sum(durations.get(item.nodeid, mean) for item in members) for key, members in units.items()}
    owner = shard_owners(weight, count)
    kept = {id(item) for key, members in units.items() if owner[key] == index - 1 for item in members}
    config.hook.pytest_deselected(items=[item for item in items if id(item) not in kept])
    items[:] = [item for item in items if id(item) in kept]
