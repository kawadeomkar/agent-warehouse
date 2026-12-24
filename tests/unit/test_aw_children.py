"""The one way a run starts a child (lib/claude_vm/runs/children.py; docs/architecture/engine/8-runs.md §16.8).

Each child here is a real process, a probe that reports what it was given: its environment's marker, its process group
and session, the signals it ignores or blocks (as Python reads them, and on Linux as the kernel shows a program that is
not Python), and the descriptors it has open. A child meant to outlive its run is outlive's: unmarked, in a session of
its own, its standard streams /dev/null, in no registry. A child runs in the folder it is given, which is an absolute
path, and otherwise where the run does. A run started with another job's marker carries none from the moment its program
hands the verb on, and nor do the children it starts outside start (route.py's ssh, proc.py's ps); started so, the
program runs itself again once without the marker, its pid, words and ignored signals kept, and writes nothing, and an
ordinary start runs once (review 460, finding 1). A child the terminal
stopped is asking's, route.py's ssh in a process group of its own among them, and one stopped for any other reason is
not. The rules with a test of their own: what a forked child runs before its exec is signal's two calls alone; in the
new engine's code a child process is started only through children.py, the SSH runner's among them, by a scan for every
way Python starts one, the standard library's own in platform among them; close_fds is never turned off; no process is
forked without an exec (a forked child keeps every lock the run holds, since a descriptor that is not inheritable is
closed only at an exec); pass_fds and set_inheritable(..., True), and every other way to make a descriptor inheritable,
appear only in children.start and where HANDING names the agents' server's descriptor for a sign-in's code and layer
1's events pipe, each function there that takes one taking it as pass_fds by its name alone; and every
module of runs/ that takes a kernel lock is one children.HOLDERS reads, so that its locks are refused too.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import errno
import importlib.util
import itertools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
from collections.abc import Iterator
from pathlib import Path

import pytest
from harness import REPO, _default_signals, repo_files
from test_aw_locks import _flocks_and_lock_folders
from test_aw_packages import NEW_MODULES

from claude_vm import proc, route
from claude_vm.cli import main
from claude_vm.fleet import paths
from claude_vm.runs import attached, children
from claude_vm.runs import job as jobs
from claude_vm.schema import patterns
from claude_vm.tui import live_region

AW = REPO / "tools" / "aw"
PIPE, DEVNULL = asyncio.subprocess.PIPE, asyncio.subprocess.DEVNULL
OTHER_JOB = "0123456789abcdef"

# A child that says what it was given, as JSON on its standard output: its pid, process group and session, the job's
# marker, which signals it ignores or blocks, by number (every one a handler can be given, but SIGPIPE and SIGXFSZ,
# which Python ignores itself at its start), every descriptor it has open past its standard streams, and what it read
# from the descriptor named as its argument, where one is.
PROBE = r"""
import json, os, resource, signal, sys
SIGNALS = sorted(
    set(signal.valid_signals())
    - {signal.SIGKILL, signal.SIGSTOP, signal.SIGPIPE, getattr(signal, "SIGXFSZ", signal.SIGPIPE)}
)
soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
limit = soft if 0 < soft < 65536 else 65536
fds = []
for fd in range(3, limit):
    try:
        os.fstat(fd)
    except OSError:
        continue
    fds.append(fd)
read = None
if len(sys.argv) > 1:
    with os.fdopen(int(sys.argv[1]), "rb") as stream:
        read = stream.read().decode()
blocked = signal.pthread_sigmask(signal.SIG_BLOCK, [])
print(json.dumps({
    "pid": os.getpid(),
    "group": os.getpgrp(),
    "session": os.getsid(0),
    "marker": os.environ.get("AGENT_WAREHOUSE_JOB"),
    "ignored": [int(one) for one in SIGNALS if signal.getsignal(one) == signal.SIG_IGN],
    "blocked": sorted(int(one) for one in SIGNALS if one in blocked),
    "fds": fds,
    "read": read,
}))
"""
# A child that waits until its standard input closes.
WAITS = "import sys; sys.stdin.read()"
# A child meant to outlive its run, as an editor or a page's opener is: it writes what it was given into the file named
# as its argument - its pid, session, the job's marker, and whether each standard stream is /dev/null - and then waits.
OPENS = r"""
import json, os, sys, time
null = os.stat(os.devnull)
streams = []
for fd in (0, 1, 2):
    found = os.fstat(fd)
    streams.append((found.st_dev, found.st_ino) == (null.st_dev, null.st_ino))
with open(sys.argv[1] + ".part", "w") as out:
    json.dump({
        "pid": os.getpid(),
        "session": os.getsid(0),
        "marker": os.environ.get("AGENT_WAREHOUSE_JOB"),
        "null": streams,
    }, out)
os.rename(sys.argv[1] + ".part", sys.argv[1])
time.sleep(300)
"""
# A stand-in that writes the job's marker its environment holds, or "none", into the file named by its own name and
# a suffix, then prints nothing and exits 0: what route.py's ssh -G and proc.py's ps are, in a test.
RECORDS_MARKER = '#!/bin/sh\nprintf "%s\\n" "${AGENT_WAREHOUSE_JOB:-none}" >> "$0.marker"\nexit 0\n'


@pytest.fixture
def made(home: Path) -> Iterator[jobs.Job]:
    """A job of this process's own, as the run that starts the children has; dropped after the test."""
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
    )
    yield job
    jobs.drop(job)


def _probe(
    job: jobs.Job,
    own: str,
    *,
    kind: str = children.PROGRAM,
    env: dict[str, str] | None = None,
    pass_fds: tuple[int, ...] = (),
    argument: tuple[str, ...] = (),
) -> dict:
    """What a probe started through children.start says it was given."""

    async def run() -> dict:
        process = await children.start(
            job,
            [sys.executable, "-I", "-c", PROBE, *argument],
            own,
            dict(os.environ) if env is None else env,
            DEVNULL,
            PIPE,
            PIPE,
            kind,
            pass_fds=pass_fds,
        )
        out, err = await asyncio.wait_for(process.communicate(), 60)
        assert process.returncode == 0, err.decode(errors="replace")
        return json.loads(out)

    return asyncio.run(run())


@pytest.fixture
def nothing_starts(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Every child asyncio was asked to start, by any module, recorded and none started."""
    asked: list[tuple] = []

    async def recorded(*argv, **given):
        asked.append((argv, given))
        raise AssertionError("a child was started")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", recorded)
    return asked


# ---------------------------------------------------------------- the environment ----


def test_unmarked_takes_the_job_s_marker_away(made) -> None:
    # The program's own name for it, which it takes out of its environment at its start, is the same.
    assert children.MARKER == "AGENT_WAREHOUSE_JOB" == main.MARKER and patterns.full("job_id", made.id)
    assert main.MARKERS == (children.MARKER, "AGENT_WAREHOUSE_ENV_MADE")
    marked = {"PATH": "/usr/bin", children.MARKER: made.id}
    assert children.unmarked(marked) == {"PATH": "/usr/bin"}
    # A copy: what was given is left as it was.
    assert marked == {"PATH": "/usr/bin", children.MARKER: made.id}


def test_only_the_run_that_made_a_job_marks_a_child_with_it(made, nothing_starts) -> None:
    other = jobs.Job(made.folder.parent / OTHER_JOB)
    with pytest.raises(RuntimeError, match="not this process's"):
        asyncio.run(children.start(other, ["true"], children.GROUP, {}, DEVNULL, DEVNULL, DEVNULL, children.PROGRAM))
    assert nothing_starts == [] and children.live(other) == []


# ---------------------------------------------------------------- a child, started each way ----


@pytest.mark.parametrize("kind", [children.SSH, children.ANSIBLE, children.PROGRAM])
def test_a_child_in_a_group_of_its_own_carries_the_job_s_marker(made, kind) -> None:
    # Even given another job's marker: the child carries its own run's.
    found = _probe(made, children.GROUP, kind=kind, env={**os.environ, children.MARKER: OTHER_JOB})
    assert found["marker"] == made.id
    # A group of its own, which the terminal's Ctrl-C never reaches, in the run's own session.
    assert found["group"] == found["pid"] != os.getpgrp()
    assert found["session"] == os.getsid(0)


@pytest.mark.parametrize("kind", [children.SSH, children.ANSIBLE, children.PROGRAM])
def test_a_child_in_a_session_of_its_own_carries_the_job_s_marker(made, kind) -> None:
    found = _probe(made, children.SESSION, kind=kind)
    assert found["marker"] == made.id
    assert found["session"] == found["group"] == found["pid"] != os.getsid(0)


@pytest.mark.parametrize("own", children.OWN)
def test_a_shared_master_carries_no_marker_and_is_entered_in_no_registry(made, own) -> None:
    # Even handed an environment that carries the run's marker.
    found = _probe(made, own, kind=children.MASTER, env={**os.environ, children.MARKER: made.id})
    assert found["marker"] is None
    assert children.live(made) == []


# What the run ignores and blocks in the signals test: as a run started under nohup or with & ignores SIGINT, SIGHUP
# and SIGQUIT, and more besides, which a child would keep (review/code/C2.md 4). Never SIGCHLD, which the run's own
# asyncio needs.
IGNORED = (
    signal.SIGINT,
    signal.SIGHUP,
    signal.SIGQUIT,
    signal.SIGUSR1,
    signal.SIGALRM,
    signal.SIGTSTP,
    signal.SIGTTIN,
    signal.SIGTTOU,
)
BLOCKED = (signal.SIGTERM, signal.SIGUSR2, signal.SIGALRM)


def _ignoring_and_blocking():
    """IGNORED ignored and BLOCKED blocked in this process, and a function that puts them back."""
    previous = {one: signal.getsignal(one) for one in IGNORED}
    assert None not in previous.values(), "a handler this test could not put back"
    for one in IGNORED:
        signal.signal(one, signal.SIG_IGN)
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, set(BLOCKED))

    def put_back() -> None:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        for one, handler in previous.items():
            signal.signal(one, handler)

    return put_back


@pytest.mark.parametrize("own", children.OWN)
def test_a_child_has_every_signal_at_its_default_even_where_the_run_ignores_or_blocks_them(made, own) -> None:
    put_back = _ignoring_and_blocking()
    try:
        # A child started any other way keeps them so: the probe sees what this test set.
        plain = json.loads(
            subprocess.run([sys.executable, "-I", "-c", PROBE], capture_output=True, check=True, timeout=60).stdout
        )
        found = _probe(made, own)
    finally:
        put_back()
    assert (plain["ignored"], plain["blocked"]) == (sorted(map(int, IGNORED)), sorted(map(int, BLOCKED)))
    assert (found["ignored"], found["blocked"]) == ([], [])


def _status_masks(text: str) -> tuple[int, int]:
    """SigIgn and SigBlk of a process's status, as Linux writes them."""
    masks = dict(line.split(":\t", 1) for line in text.splitlines() if line.startswith(("SigIgn:", "SigBlk:")))
    return int(masks["SigIgn"], 16), int(masks["SigBlk"], 16)


@pytest.mark.skipif(not Path("/proc/self/status").is_file(), reason="the kernel's own masks are Linux's to show")
@pytest.mark.parametrize("own", children.OWN)
def test_a_program_that_is_not_python_has_no_signal_ignored_or_blocked(made, own) -> None:
    # Python ignores SIGPIPE itself at its start, so only a program that is not Python shows that a child has it at
    # its default: with it ignored, a pipe that closes under a child never ends it.
    cat = shutil.which("cat")
    assert cat is not None
    put_back = _ignoring_and_blocking()
    try:
        plain = subprocess.run([cat, "/proc/self/status"], capture_output=True, text=True, check=True, timeout=60)

        async def run() -> str:
            process = await children.start(
                made, [cat, "/proc/self/status"], own, dict(os.environ), DEVNULL, PIPE, PIPE, children.PROGRAM
            )
            out, _ = await asyncio.wait_for(process.communicate(), 60)
            return out.decode()

        found = asyncio.run(run())
    finally:
        put_back()
    ignored, blocked = _status_masks(plain.stdout)
    assert ignored and blocked, plain.stdout
    assert _status_masks(found) == (0, 0), found


@pytest.mark.parametrize("own", children.OWN)
def test_a_pipe_named_in_pass_fds_reaches_the_child_and_no_other_descriptor_does(made, own) -> None:
    read, write = os.pipe()
    # A descriptor any child inheriting this process's would get: it never reaches one of a run's.
    other = os.open(os.devnull, os.O_RDONLY)
    os.set_inheritable(other, True)
    try:
        os.write(write, b"handed on purpose")
        os.close(write)
        found = _probe(made, own, pass_fds=(read,), argument=(str(read),))
    finally:
        os.close(read)
        os.close(other)
    assert found["read"] == "handed on purpose"
    # The job's lock, the other descriptor and the loop's own are all closed in it: only the pipe is open.
    assert found["fds"] == [read]


@pytest.mark.parametrize("own", children.OWN)
def test_with_nothing_named_no_descriptor_but_the_standard_streams_reaches_the_child(made, own) -> None:
    # Python keeps close_fds on where pass_fds names any: with none named, nothing else does.
    other = os.open(os.devnull, os.O_RDONLY)
    os.set_inheritable(other, True)
    try:
        found = _probe(made, own)
    finally:
        os.close(other)
    assert found["fds"] == []


def _lock(job: jobs.Job) -> int:
    held = jobs.locks_held()
    [descriptor] = [descriptor for descriptor, name in held.items() if name == f"job {job.id}'s lock"]
    return descriptor


@pytest.mark.parametrize("way", ["pass_fds", "a duplicate in pass_fds", "standard output", "standard input"])
def test_a_child_is_never_handed_a_lock_and_nothing_starts(made, nothing_starts, way) -> None:
    lock = _lock(made)
    duplicate = os.dup(lock)
    streams = {"stdin": DEVNULL, "stdout": DEVNULL, "stderr": DEVNULL}
    handed: tuple[int, ...] = ()
    if way == "pass_fds":
        handed = (lock,)
    elif way == "a duplicate in pass_fds":
        handed = (duplicate,)
    else:
        streams["stdout" if way == "standard output" else "stdin"] = lock
    try:
        with pytest.raises(children.LockRefused) as refused:
            asyncio.run(
                children.start(
                    made,
                    [sys.executable, "-I", "-c", "pass"],
                    children.GROUP,
                    dict(os.environ),
                    streams["stdin"],
                    streams["stdout"],
                    streams["stderr"],
                    children.ANSIBLE,
                    pass_fds=handed,
                )
            )
    finally:
        os.close(duplicate)
    # By the lock's name.
    assert f"job {made.id}'s lock" in str(refused.value)
    assert nothing_starts == [] and children.live(made) == []


@pytest.mark.parametrize(
    ("given", "error", "said"),
    [
        ({"kind": "editor"}, ValueError, "no kind of child"),
        ({"own": "pgrp"}, ValueError, "no way to keep a child"),
        ({"argv": "true"}, TypeError, "list of str"),
        ({"argv": []}, TypeError, "list of str"),
        ({"stdin": None}, ValueError, "never reads the run's own standard input"),
        ({"stdin": 0}, ValueError, "never reads the run's own standard input"),
        ({"stdin": "the run's own"}, ValueError, "never reads the run's own standard input"),
        ({"kind": children.OUTLIVING}, ValueError, "started by outlive, never by start"),
        ({"own": children.SESSION, "stdin": PIPE}, ValueError, "/dev/null"),
        ({"pass_fds": ("3",)}, TypeError, "descriptors"),
        ({"pass_fds": (True,)}, TypeError, "descriptors"),
        ({"cwd": "relative"}, ValueError, "absolute path"),
        ({"cwd": b"/tmp"}, ValueError, "absolute path"),
    ],
)
def test_a_child_asked_for_wrongly_is_refused_and_nothing_starts(made, nothing_starts, given, error, said) -> None:
    words = {
        "argv": ["true"],
        "own": children.GROUP,
        "env": {},
        "stdin": DEVNULL,
        "stdout": DEVNULL,
        "stderr": DEVNULL,
        "kind": children.PROGRAM,
    }
    words.update(given)
    if words["stdin"] == "the run's own":
        # A file whose descriptor is this process's own standard input, as sys.stdin's is.
        words["stdin"] = _Fileno(0)
    with pytest.raises(error, match=said):
        asyncio.run(children.start(made, **words))
    assert nothing_starts == [] and children.live(made) == []


class _Fileno:
    """A stream that is the descriptor it names."""

    def __init__(self, fd: int) -> None:
        self.fd = fd

    def fileno(self) -> int:
        return self.fd


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_a_lock_on_a_standard_stream_the_child_would_inherit_is_refused_and_nothing_starts(
    made, nothing_starts, stream
) -> None:
    # A stream given as None is this process's own descriptor 1 or 2, inherited: a lock's duplicate there would reach
    # the child, and hold the lock past the run's kill (review/code/C2.md 3).
    number = 1 if stream == "stdout" else 2
    saved = os.dup(number)
    os.dup2(_lock(made), number)
    try:
        with pytest.raises(children.LockRefused) as refused:
            asyncio.run(
                children.start(
                    made,
                    [sys.executable, "-I", "-c", "pass"],
                    children.GROUP,
                    dict(os.environ),
                    DEVNULL,
                    None if stream == "stdout" else DEVNULL,
                    None if stream == "stderr" else DEVNULL,
                    children.ANSIBLE,
                )
            )
    finally:
        os.dup2(saved, number)
        os.close(saved)
    assert f"descriptor {number} holds job {made.id}'s lock" in str(refused.value)
    assert nothing_starts == [] and children.live(made) == []


def test_a_child_given_a_folder_runs_there_and_one_given_none_where_the_run_does(made, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "the child's"
    folder.mkdir()

    async def run(**given) -> str:
        process = await children.start(
            made,
            [sys.executable, "-I", "-c", "import os; print(os.getcwd())"],
            children.GROUP,
            dict(os.environ),
            DEVNULL,
            PIPE,
            DEVNULL,
            children.PROGRAM,
            **given,
        )
        out, _ = await asyncio.wait_for(process.communicate(), 60)
        return os.path.realpath(out.decode().strip())

    assert asyncio.run(run(cwd=folder)) == os.path.realpath(folder)
    assert asyncio.run(run()) == os.path.realpath(tmp_path)


def test_a_standard_stream_the_child_inherits_that_is_no_lock_is_handed_over(made) -> None:
    async def run() -> int:
        process = await children.start(
            made,
            [sys.executable, "-I", "-c", "pass"],
            children.GROUP,
            dict(os.environ),
            DEVNULL,
            None,
            None,
            children.PROGRAM,
        )
        return await asyncio.wait_for(process.wait(), 60)

    assert asyncio.run(run()) == 0


# ---------------------------------------------------------------- the registry ----


def test_the_registry_holds_the_run_s_live_children_by_kind_until_each_ends(made) -> None:
    async def run() -> None:
        waits = [sys.executable, "-I", "-c", WAITS]
        started = await children.start(
            made, waits, children.SESSION, dict(os.environ), DEVNULL, DEVNULL, DEVNULL, children.ANSIBLE
        )
        held = await children.start(
            made, waits, children.GROUP, dict(os.environ), PIPE, DEVNULL, DEVNULL, children.PROGRAM
        )
        runner = await children.start(
            made, waits, children.GROUP, dict(os.environ), PIPE, DEVNULL, DEVNULL, children.SSH
        )
        try:
            # A session child with /dev/null for its input has ended already, or soon will.
            await asyncio.wait_for(started.wait(), 60)
            assert [child.process for child in children.live(made)] == [held, runner]
            assert [child.process for child in children.live(made, children.SSH)] == [runner]
            assert [child.pid for child in children.live(made, children.PROGRAM)] == [held.pid]
            assert children.live(made, children.ANSIBLE) == []
            assert held.stdin is not None
            held.stdin.close()
            await asyncio.wait_for(held.wait(), 60)
            assert [child.process for child in children.live(made)] == [runner]
        finally:
            for process in (held, runner):
                if process.returncode is None:
                    process.kill()
                    await process.wait()
        assert children.live(made) == []

    asyncio.run(run())


# ---------------------------------------------------------------- a child meant to outlive its run ----


def _opened(out: Path) -> dict:
    """What an outliving stand-in said it was given, once it has written it."""
    deadline = time.monotonic() + 60
    while not out.is_file():
        if time.monotonic() > deadline:
            pytest.fail("the outliving child said nothing within a minute")
        time.sleep(0.02)
    return json.loads(out.read_text())


def test_a_child_meant_to_outlive_its_run_is_unmarked_in_a_session_of_its_own_and_in_no_registry(
    made, tmp_path
) -> None:
    out = tmp_path / "opened"
    # Even handed the run's marker, and another job's: it carries none.
    for given in ({children.MARKER: made.id}, {children.MARKER: OTHER_JOB}):
        if out.exists():
            out.unlink()
        process = children.outlive(made, [sys.executable, "-I", "-c", OPENS, str(out)], {**os.environ, **given})
        try:
            said = _opened(out)
            assert said["pid"] == process.pid and said["marker"] is None
            assert said["session"] == process.pid != os.getsid(0)
            assert said["null"] == [True, True, True]
            # Entered in no registry the run's end ends, and known to the end as one it leaves.
            assert children.live(made) == [] and process.pid in children.outliving()
        finally:
            process.kill()
            process.wait(timeout=60)
        assert process.pid not in children.outliving()


def test_a_page_s_opener_no_run_starts_is_unmarked_in_a_session_of_its_own_on_dev_null(tmp_path) -> None:
    out = tmp_path / "opened"
    process = children.start_opener(
        [sys.executable, "-I", "-c", OPENS, str(out)], {**os.environ, children.MARKER: OTHER_JOB}
    )
    try:
        said = _opened(out)
        assert said["pid"] == process.pid and said["marker"] is None
        assert said["session"] == process.pid != os.getsid(0) and said["null"] == [True, True, True]
        assert process.pid in children.outliving()
    finally:
        process.kill()
        process.wait(timeout=60)


def test_a_child_meant_to_outlive_its_run_has_every_signal_at_its_default(made, tmp_path) -> None:
    # As every child has: what the run ignored or blocked is not the editor's to keep. Its standard output is
    # /dev/null, so the probe's answer goes to a file it is given.
    out = tmp_path / "probed"
    to_a_file = PROBE.replace("print(json.dumps(", f"open({str(out)!r}, 'w').write(json.dumps(", 1)
    assert to_a_file != PROBE
    put_back = _ignoring_and_blocking()
    try:
        process = children.outlive(made, [sys.executable, "-I", "-c", to_a_file], dict(os.environ))
    finally:
        put_back()
    try:
        assert process.wait(timeout=60) == 0
    finally:
        if process.poll() is None:
            process.kill()
    found = json.loads(out.read_text())
    assert (found["ignored"], found["blocked"], found["marker"]) == ([], [], None)
    assert found["session"] == found["pid"] != os.getsid(0)
    assert process.pid not in children.outliving()


def test_only_the_run_that_made_a_job_starts_a_child_meant_to_outlive_it(made) -> None:
    other = jobs.Job(made.folder.parent / OTHER_JOB)
    with pytest.raises(RuntimeError, match="not this process's"):
        children.outlive(other, ["true"], {})
    with pytest.raises(TypeError, match="list of str"):
        children.outlive(made, "true", {})
    assert children.outliving() == []


# ---------------------------------------------------------------- a guard ----

# A guard, as aw vault's is: it writes what it was given into the file named as its argument - its session, the job's
# marker, whether its standard input is a pipe and its output and error /dev/null, the signals it ignores or blocks -
# then reads its standard input to its end, and says so in a second file.
GUARDS = r"""
import json, os, signal, stat, sys
null = os.stat(os.devnull)
same = lambda fd: (os.fstat(fd).st_dev, os.fstat(fd).st_ino) == (null.st_dev, null.st_ino)
catchable = set(signal.valid_signals()) - {signal.SIGKILL, signal.SIGSTOP, signal.SIGPIPE}
catchable -= {getattr(signal, "SIGXFSZ", signal.SIGPIPE)}
with open(sys.argv[1] + ".part", "w") as out:
    json.dump({
        "session": os.getsid(0),
        "marker": os.environ.get("AGENT_WAREHOUSE_JOB"),
        "pipe": stat.S_ISFIFO(os.fstat(0).st_mode),
        "null": [same(1), same(2)],
        "ignored": [int(one) for one in catchable if signal.getsignal(one) == signal.SIG_IGN],
        "blocked": sorted(int(one) for one in signal.pthread_sigmask(signal.SIG_BLOCK, [])),
    }, out)
os.rename(sys.argv[1] + ".part", sys.argv[1])
sys.stdin.buffer.read()
open(sys.argv[1] + ".ended", "w").close()
"""


def test_a_guard_is_unmarked_in_a_session_of_its_own_and_ends_at_its_pipe_s_end_alone(tmp_path) -> None:
    """A guard outlives its starter however that ends, by the end of a pipe whose write end the starter alone holds:
    unmarked, in a session of its own, so that no terminal stops it, hangs it up or reaches it with a Ctrl-C, the
    signals at their defaults, and nothing but that end of its starter's (fleet/vault_verb.py's _guard)."""
    out = tmp_path / "guarded"
    put_back = _ignoring_and_blocking()
    end, held = os.pipe()
    try:
        process = children.start_guard(
            [sys.executable, "-I", "-c", GUARDS, str(out)], {**os.environ, children.MARKER: OTHER_JOB}, end
        )
    finally:
        os.close(end)
        put_back()
    try:
        said = _opened(out)
        assert said == {
            "session": process.pid,
            "marker": None,
            "pipe": True,
            "null": [True, True],
            "ignored": [],
            "blocked": [],
        }
        assert said["session"] != os.getsid(0) and process.pid not in children.outliving()
        time.sleep(0.2)
        assert process.poll() is None and not Path(f"{out}.ended").exists()
    finally:
        os.close(held)
    assert process.wait(timeout=60) == 0 and Path(f"{out}.ended").exists()


# A read, as aw install --newer's are: it says on its standard output its session, the job's marker, where it runs,
# whether its standard input is /dev/null and its output and error two pipes apart, whether it could open the terminal,
# and the signals it ignores or blocks; then a word on its standard error.
READS = r"""
import json, os, signal, stat, sys
null = os.stat(os.devnull)
catchable = set(signal.valid_signals()) - {signal.SIGKILL, signal.SIGSTOP, signal.SIGPIPE}
catchable -= {getattr(signal, "SIGXFSZ", signal.SIGPIPE)}
try:
    open("/dev/tty").close()
    tty = True
except OSError:
    tty = False
print(json.dumps({
    "session": os.getsid(0),
    "marker": os.environ.get("AGENT_WAREHOUSE_JOB"),
    "cwd": os.getcwd(),
    "null": (os.fstat(0).st_dev, os.fstat(0).st_ino) == (null.st_dev, null.st_ino),
    "pipes": [stat.S_ISFIFO(os.fstat(1).st_mode), stat.S_ISFIFO(os.fstat(2).st_mode)],
    "apart": os.fstat(1).st_ino != os.fstat(2).st_ino,
    "tty": tty,
    "ignored": [int(one) for one in catchable if signal.getsignal(one) == signal.SIG_IGN],
    "blocked": sorted(int(one) for one in signal.pthread_sigmask(signal.SIG_BLOCK, [])),
}))
print("said apart", file=sys.stderr)
"""


def test_a_read_is_unmarked_in_a_session_of_its_own_on_dev_null_with_a_pipe_for_each_stream(tmp_path) -> None:
    """aw install --newer's reads (cli/newer.py): no terminal stops one, hangs it up or reaches it with a Ctrl-C, and a
    question it asks there fails at once; the signals at their defaults, whatever its starter ignored or blocked."""
    put_back = _ignoring_and_blocking()
    try:
        process = children.start_read(
            [sys.executable, "-I", "-c", READS], {**os.environ, children.MARKER: OTHER_JOB}, tmp_path
        )
    finally:
        put_back()
    with process:
        out, err = process.communicate(timeout=60)
    assert json.loads(out) == {
        "session": process.pid,
        "marker": None,
        "cwd": os.path.realpath(tmp_path),
        "null": True,
        "pipes": [True, True],
        "apart": True,
        "tty": False,
        "ignored": [],
        "blocked": [],
    }
    assert (process.returncode, err) == (0, b"said apart\n") and process.pid not in children.outliving()


def test_a_guard_is_never_handed_a_lock_nor_anything_but_a_descriptor(tmp_path) -> None:
    made = jobs.create(tmp_path / "jobs", "deploy", "x", None, [], {"kind": "terminal"}, True)
    try:
        [held] = [fd for fd, name in jobs.locks_held().items() if made.id in name]
        with pytest.raises(children.LockRefused, match="never handed a lock"):
            children.start_guard([sys.executable, "-I", "-c", "pass"], dict(os.environ), held)
        # Review 254, 1: a lock in pass_fds, which outlive or start_guard could give, refused where each starts.
        with pytest.raises(children.LockRefused, match="never handed a lock"):
            children._in_a_session(
                [sys.executable, "-I", "-c", "pass"], dict(os.environ), subprocess.DEVNULL, pass_fds=(held,)
            )
        for wrong in (True, -1, "3"):
            with pytest.raises(TypeError, match="read end"):
                children.start_guard(
                    [sys.executable, "-I", "-c", "pass"],
                    dict(os.environ),
                    wrong,  # type: ignore[arg-type]
                )
    finally:
        jobs.drop(made)


# ---------------------------------------------------------------- a run carries no marker it inherited ----


def test_a_run_started_with_another_job_s_marker_carries_none_and_nor_do_children_start_does_not_start(
    made, monkeypatch, engine_guard, tmp_path, capsys
) -> None:
    # A run started by a marked process - an agent's job, a terminal of an editor a run opened - is handed another
    # job's ID; its children started through start carry its own, and those started any other way carry what its
    # environment holds (review/code/C2.md 2). route.py's ssh -G and proc.py's ps, each a stand-in that says the
    # marker it was given.
    folder = tmp_path / "bin"
    folder.mkdir()
    for name in ("ps", "ssh"):
        (folder / name).write_text(RECORDS_MARKER)
        (folder / name).chmod(0o755)
    engine_guard.first_on_path(folder)
    monkeypatch.setenv(children.MARKER, OTHER_JOB)

    def children_said() -> list[str]:
        proc.snapshot(os.getpid())
        route.ssh_shown(folder / "ssh", [], "alpha")
        return [(folder / f"{name}.marker").read_text().split()[-1] for name in ("ps", "ssh")]

    # The control: a run that keeps what it was handed hands it on.
    assert children_said() == [OTHER_JOB, OTHER_JOB]
    # The program takes it out of its environment at its start, as tools/aw runs it: read at the moment main hands the
    # verb on, where children may start, so a drop made only as main returns fails (review/code/C23.md 4).
    handed_on: list[list[str]] = []
    dispatch = main.dispatch.dispatch

    def handing_on(*given, **named):
        handed_on.append(children_said())
        return dispatch(*given, **named)

    monkeypatch.setattr(main.dispatch, "dispatch", handing_on)
    assert main.main([str(AW), "help"]) == 0
    capsys.readouterr()
    assert handed_on == [["none", "none"]]
    assert children.MARKER not in os.environ
    assert children_said() == ["none", "none"]
    # A child started through start carries the run's own marker.
    assert _probe(made, children.GROUP)["marker"] == made.id


# A stand-in for tools/aw's start, main.main on this file's own path and the words, after it says, as a line of JSON in
# the file named, each time it starts: its pid, the interpreter's words, whether it is isolated and ignores SIGINT, the
# names of the variables of ours its environment holds, as Python reads it and as Linux shows it, its sys.executable and
# sys.prefix, and where it finds PyYAML (yaml), which only the test's virtualenv holds.
STARTED = r"""
import importlib.util, json, os, signal, sys
sys.path.insert(0, {lib!r})
shown = None
if os.path.isfile("/proc/self/environ"):
    with open("/proc/self/environ", "rb") as environ:
        shown = sorted(each.partition(b"=")[0].decode() for each in environ.read().split(b"\0") if each)
ours = lambda names: sorted(name for name in names if name.startswith("AGENT_WAREHOUSE_"))
start = {{
    "pid": os.getpid(), "argv": sys.orig_argv, "isolated": sys.flags.isolated,
    "ignored": signal.getsignal(signal.SIGINT) == signal.SIG_IGN, "seen": ours(os.environ),
    "shown": None if shown is None else ours(shown),
    "venv": [sys.executable, sys.prefix, getattr(importlib.util.find_spec("yaml"), "origin", None)],
}}
with open({said!r}, "a") as said:
    said.write(json.dumps(start) + "\n")
from claude_vm.cli import main
sys.exit(main.main([__file__, *sys.argv[1:]]))
"""
MADE = "AGENT_WAREHOUSE_ENV_MADE"


@pytest.mark.parametrize(
    ("where", "given", "again"),
    [
        # The job's marker runs it again wherever it starts.
        ("checkout", (children.MARKER,), True),
        # Both, in a release: one run again, without either.
        ("release", (children.MARKER, MADE), True),
        # The launcher's word alone, inherited outside a checkout: run again.
        ("release", (MADE,), True),
        # The word alone in a checkout, its own launcher's for its install, which --install-env reads: kept, one start.
        ("checkout", (MADE,), False),
        # Nothing handed: one start, in a checkout and in a release.
        ("checkout", (), False),
        ("release", (), False),
    ],
)
def test_a_start_handed_a_marker_runs_again_once_without_it_its_pid_words_and_ignored_signals_kept(
    tmp_path, where, given, again
) -> None:
    # Review 460, finding 1: main.py popped the marker from os.environ alone, so the environment the system shows for
    # the process, which an end by marker reads (proc.carrying), kept the job's ID whatever launcher started it. The
    # launcher's word that it made the environment is a checkout's own, for its install, and inherited anywhere else.
    top = tmp_path / "started"
    if where == "checkout":
        root = top / "co"
        (root / ".git").mkdir(parents=True)
        (root / "justfile").write_text("")
    else:
        root = top / paths.NAME / paths.RELEASES / "v9.9.9"
        root.mkdir(parents=True)
        (root / "release.json").write_text("{}\n")
    # The stand-in is never tools/aw, which a test reaches only through aw_kit: main reads the checkout or release
    # from the program's path alone, its folder's parent (main.checkout, then paths.kind), wherever in root it sits.
    program = root / "stand-in" / "aw"
    program.parent.mkdir()
    said = top / "starts"
    program.write_text(STARTED.format(lib=str(REPO / "lib"), said=str(said)))
    assert paths.kind(root) == ("installed" if where == "release" else where)
    env = {"PATH": os.defpath, "HOME": str(top / "home"), **dict.fromkeys(given, OTHER_JOB)}
    # The interpreter by another spelling of its path, so that the run again's argv[0], sys.executable, differs from it.
    interpreter = Path(sys.executable)
    spelled = str(interpreter.parent / ".." / interpreter.parent.name / interpreter.name)
    # A start that ignores SIGINT, as one under nohup or with & does, and a word with a space in it.
    started = subprocess.Popen(
        ["/bin/sh", "-c", 'trap "" INT; exec "$@"', "sh", spelled, "-I", str(program), "help", "two words"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out, err = started.communicate(timeout=60)
    assert "Traceback" not in err, err
    starts = [json.loads(line) for line in said.read_text().splitlines()]
    first, last = starts[0], starts[-1]
    linux = first["shown"] is not None
    assert first["seen"] == sorted(given) and (not linux or first["shown"] == sorted(given)), first
    assert len(starts) == (2 if again else 1), starts
    assert {each["pid"] for each in starts} == {started.pid}
    assert last["argv"][1:] == first["argv"][1:] == ["-I", str(program), "help", "two words"]
    # argv[0] as the platform's start makes it: on Linux the one handed, spelled at the first start and
    # sys.executable at the run again; macOS's framework stub hands its Python.app's own path to both (H55, PR #394).
    if again:
        assert last["argv"][0] == (sys.executable if first["argv"][0] == spelled else first["argv"][0]), starts
    # Each start the test's virtualenv's, by its interpreter, its prefix and a package only it holds.
    venv = [sys.executable, sys.prefix, importlib.util.find_spec("yaml").origin]
    assert all(each["venv"] == venv for each in starts), (venv, starts)
    assert last["isolated"] == 1 and last["ignored"] and first["ignored"], starts
    kept = [] if again else sorted(given)
    assert last["seen"] == kept and (not linux or last["shown"] == kept), last
    # Nothing written at either start: neither the home nor any file beside the program's own.
    assert sorted(each.name for each in top.iterdir()) == sorted([root.relative_to(top).parts[0], "starts"])


def test_a_marked_start_with_pythonexecutable_set_runs_the_verb_and_never_the_program_it_names(tmp_path) -> None:
    # Review 484, finding 3: CPython makes sys.executable the program PYTHONEXECUTABLE names, under -I too, so a run
    # again would exec that program with the start's words. A stand-in for it, in a virtualenv of the test's own
    # pyvenv.cfg, which the start then takes as its own, says it ran in a file beside it.
    top = tmp_path / "started"
    root = top / paths.NAME / paths.RELEASES / "v9.9.9"
    root.mkdir(parents=True)
    (root / "release.json").write_text("{}\n")
    program = root / "stand-in" / "aw"
    program.parent.mkdir()
    said = top / "starts"
    program.write_text(STARTED.format(lib=str(REPO / "lib"), said=str(said)))
    elsewhere = tmp_path / "elsewhere" / "bin" / "python"
    elsewhere.parent.mkdir(parents=True)
    shutil.copy(Path(sys.prefix, "pyvenv.cfg"), tmp_path / "elsewhere")
    elsewhere.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$0.ran"\nexit 9\n')
    elsewhere.chmod(0o755)
    marked = dict.fromkeys((children.MARKER, MADE), OTHER_JOB)
    env = {"PATH": os.defpath, "HOME": str(top / "home"), "PYTHONEXECUTABLE": str(elsewhere), **marked}
    started = subprocess.run(
        [sys.executable, "-I", str(program), "help"], env=env, capture_output=True, text=True, timeout=60
    )
    assert not Path(f"{elsewhere}.ran").exists(), Path(f"{elsewhere}.ran").read_text()
    assert started.returncode == 0 and "Traceback" not in started.stderr, started.stderr
    assert "aw help" in started.stdout, started.stdout
    starts = [json.loads(line) for line in said.read_text().splitlines()]
    # One start, whose sys.executable is the program named: the case is met, and nothing ran again.
    assert len(starts) == 1 and starts[0]["venv"][0] == str(elsewhere), starts
    assert starts[0]["seen"] == sorted(marked), starts


# ---------------------------------------------------------------- a child the terminal stopped ----


def test_a_child_the_terminal_stopped_is_asking_and_one_stopped_otherwise_is_not(made) -> None:
    """A person's SIGSTOP is read by stopped_by and is no question; SIGTTIN and SIGTTOU sent to the child's group are
    asking's, read again at the next look, the child left stopped and never reaped. A failure says what stopped_by,
    waitid and ps read: on macOS asyncio's watcher may take a stop from waitid, never from stopped_by (card C43)."""

    def said(pid: int, what: str) -> str:
        return f"{what}: stopped_by reads {children.stopped_by(pid)}, waitid {_look(pid)}, ps says {_state(pid)!r}"

    async def until(check, what: str, pid: int) -> None:
        deadline = time.monotonic() + 30
        while not check():
            if time.monotonic() > deadline:
                pytest.fail(said(pid, f"{what} within 30 s"))
            await asyncio.sleep(0.02)

    async def run() -> None:
        process = await children.start(
            made,
            [sys.executable, "-I", "-c", WAITS],
            children.GROUP,
            dict(os.environ),
            PIPE,
            DEVNULL,
            DEVNULL,
            children.SSH,
        )
        try:
            [child] = children.live(made)
            assert child.program == os.path.basename(sys.executable)
            assert children.asking(made) == []
            assert children.stopped_by(process.pid) is None
            # Stopped by a person's SIGSTOP, as a debugger stops one: no question, and not the run's to end.
            os.kill(process.pid, signal.SIGSTOP)
            await until(lambda: children.stopped_by(process.pid) == signal.SIGSTOP, "the child stopped", process.pid)
            assert children.asking(made) == []
            os.kill(process.pid, signal.SIGCONT)
            await until(lambda: children.stopped_by(process.pid) is None, "the child going on", process.pid)
            # Named here, never read off the module's own tuple, which a test reading it would shrink with: SIGTTOU is
            # the stop OpenSSH's readpassphrase makes, turning the echo off before it reads (review/code/C23.md 1).
            assert children.AT_THE_TERMINAL == (signal.SIGTTIN, signal.SIGTTOU)
            for signum in (signal.SIGTTIN, signal.SIGTTOU):
                # What the terminal sends a group that reads it, or writes or changes it, not being its own.
                await _stop(process.pid, signum)
                asking = [(child, signum)]
                await until(lambda asking=asking: children.asking(made) == asking, "the child asking", process.pid)
                # Read and left as it was: still stopped, still the run's, never reaped, and read so at the next look.
                await asyncio.sleep(0.1)
                if children.stopped_by(process.pid) != signum or children.asking(made) != asking:
                    pytest.fail(said(process.pid, f"{signum.name}: read by asking, and not at its next look"))
                assert process.returncode is None
                assert children.live(made) == [child]
                os.kill(process.pid, signal.SIGCONT)
                await until(lambda: children.asking(made) == [], "the child going on", process.pid)
        finally:
            process.kill()
            await process.wait()
        assert children.asking(made) == []

    asyncio.run(run())


# A child that starts one of its own, which stops itself with SIGSTOP, says its pid and waits on its standard input.
PARENT_OF_A_STOPPED = (
    "import os, subprocess, sys\n"
    "stops = 'import os, signal; os.kill(os.getpid(), signal.SIGSTOP)'\n"
    "stopped = subprocess.Popen([sys.executable, '-I', '-c', stops])\n"
    "print(stopped.pid, flush=True)\n"
    "sys.stdin.read()\n"
)


def test_stopped_by_reads_a_child_of_this_process_alone(made) -> None:
    """A stopped process that is no child of this one, a child's own child stopped by SIGSTOP as ps shows, is read as
    None by stopped_by, where its parent, stopped too, is read: on macOS the read takes the child's record from the
    kernel by its pid and keeps it only where its parent is this process (card C43)."""
    stopped: list[int] = []

    async def run() -> None:
        process = await children.start(
            made,
            [sys.executable, "-I", "-c", PARENT_OF_A_STOPPED],
            children.GROUP,
            dict(os.environ),
            PIPE,
            PIPE,
            DEVNULL,
            children.SSH,
        )
        try:
            assert process.stdout is not None
            stopped.append(int(await asyncio.wait_for(process.stdout.readline(), 30)))
            deadline = time.monotonic() + 30
            while not _state(stopped[0]).startswith("T"):
                assert time.monotonic() < deadline, f"its child never stopped: ps says {_state(stopped[0])!r}"
                await asyncio.sleep(0.05)
            assert children.stopped_by(stopped[0]) is None, _where()
            # The control: the same read of this process's own child, stopped the same way.
            os.kill(process.pid, signal.SIGSTOP)
            deadline = time.monotonic() + 30
            while children.stopped_by(process.pid) != signal.SIGSTOP:
                assert time.monotonic() < deadline, f"stopped_by reads {children.stopped_by(process.pid)}"
                await asyncio.sleep(0.05)
        finally:
            for pid in stopped:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
            process.kill()
            await process.wait()

    asyncio.run(run())


# What a waitid that reaps nothing says of a child: "none", or the change's kind and its signal (its status, for an
# exit). Each look is two such words, "<asking's>/<every change's>": asking's own question (WSTOPPED alone), then one
# that also asks for an exit and a SIGCONT, so that a stop that is gone says what took its place (card C43).
CHANGES = {
    os.CLD_EXITED: "exited",
    os.CLD_KILLED: "killed",
    os.CLD_DUMPED: "dumped",
    os.CLD_TRAPPED: "trapped",
    os.CLD_STOPPED: "stopped",
    os.CLD_CONTINUED: "continued",
}
SIGNAL_NAMES = {int(one): one.name for one in signal.Signals}


def _waitid_says(pid: int, flags: int) -> str:
    try:
        seen = os.waitid(os.P_PID, pid, flags | os.WNOHANG | os.WNOWAIT)
    except OSError as error:
        return f"error {errno.errorcode.get(error.errno or 0, error.errno)}"
    if seen is None:
        return "none"
    kind = CHANGES.get(seen.si_code, f"code {seen.si_code}")
    status = str(seen.si_status) if kind == "exited" else SIGNAL_NAMES.get(seen.si_status, str(seen.si_status))
    return f"{kind} {status}"


def _look(pid: int) -> str:
    return f"{_waitid_says(pid, os.WSTOPPED)}/{_waitid_says(pid, os.WEXITED | os.WSTOPPED | os.WCONTINUED)}"


def _in_runs(looks: list[str]) -> list[list]:
    """Looks in order, each run of one answer as [answer, how many times]."""
    found: list[list] = []
    for look in looks:
        if found and found[-1][0] == look:
            found[-1][1] += 1
        else:
            found.append([look, 1])
    return found


def _state(pid: int) -> str:
    """The process table's state of pid, as ps gives it: T for stopped."""
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


async def _stop(pid: int, signum: signal.Signals) -> None:
    """Send signum to pid's group till ps says it is stopped 0.1 s on, five times at most: macOS now and then undoes a
    stop that comes right after a SIGCONT."""
    for _ in range(5):
        os.killpg(pid, signum)
        await asyncio.sleep(0.1)
        if _state(pid).startswith("T"):
            return


def _first_stop_kept(looks: list[str], name: str) -> bool:
    """Whether stopped_by's word of a look named the stop, and from the first look that named it on, every look."""
    stopped = [look.split("/")[0] == name for look in looks]
    return True in stopped and all(stopped[stopped.index(True) :])


def _where() -> dict:
    """The system, the Python and the threads of this process, by name: a child watcher's among them, where asyncio
    keeps one."""
    return {
        "system": sys.platform,
        "python": sys.version.split()[0],
        "threads": sorted(thread.name for thread in threading.enumerate()),
    }


def test_a_stop_sent_to_a_child_s_group_is_read_at_every_look_till_it_goes_on(made) -> None:
    """Three turns of SIGTTIN then SIGTTOU, each sent to the group of a child children.start made, which asyncio
    watches, and taken off by SIGCONT: stopped_by reads the stop at every look from the first that reads it till the
    SIGCONT, and none after it. Each look is stopped_by's word then waitid's two (_look), said whole in the failure
    with the process table's state: on macOS asyncio's watcher may take a stop from waitid (card C43)."""
    argv = [sys.executable, "-I", "-c", WAITS]
    report: dict = {"problems": []}

    def look(pid: int) -> str:
        signum = children.stopped_by(pid)
        return f"{'none' if signum is None else SIGNAL_NAMES.get(signum, str(signum))}/{_look(pid)}"

    async def looks(pid: int, count: int) -> list[str]:
        seen = []
        for _ in range(count):
            seen.append(look(pid))
            await asyncio.sleep(0.01)
        return seen

    async def run() -> None:
        process = await children.start(
            made, argv, children.GROUP, dict(os.environ), PIPE, DEVNULL, DEVNULL, children.SSH
        )
        report.update(_where())
        report["turns"] = []
        try:
            for turn in range(3):
                for signum in (signal.SIGTTIN, signal.SIGTTOU):
                    await _stop(process.pid, signum)
                    stopped = await looks(process.pid, 50)
                    state = _state(process.pid)
                    os.kill(process.pid, signal.SIGCONT)
                    going_on = []
                    for _ in range(200):
                        going_on.append(look(process.pid))
                        if going_on[-1].startswith("none/"):
                            break
                        await asyncio.sleep(0.01)
                    report["turns"].append(
                        {
                            "sent": signum.name,
                            "looks": _in_runs(stopped),
                            "ps": state,
                            "after SIGCONT": _in_runs(going_on),
                        }
                    )
                    if not _first_stop_kept(stopped, signum.name):
                        report["problems"].append(f"turn {turn}, {signum.name}: not read at every look, ps {state!r}")
                    if not going_on[-1].startswith("none/"):
                        report["problems"].append(f"turn {turn}, {signum.name}: still stopped 2 s after SIGCONT")
        finally:
            process.kill()
            report["status"] = await process.wait()

    asyncio.run(run())
    turns = report.pop("turns")
    said = "\n".join(["card C43, what stopped_by/waitid gave:", json.dumps(report), *map(json.dumps, turns)])
    assert not report["problems"], said


CANCELS = {
    "timeout-block-ends-at-start": ("block", "timeout", TimeoutError, 1, 0, (), True),
    "cancel-in-a-block": ("block", "cancel", asyncio.CancelledError, 1, 1, ("why-K14d",), True),
    "wait-for-start-times-out": ("wait_for", "timeout", TimeoutError, 1, 0, (), True),
    "wait-for-start-cancelled": ("wait_for", "cancel", asyncio.CancelledError, 1, 1, ("why-K14d",), True),
    "a-timeout-and-a-cancel": ("block", "twice", asyncio.CancelledError, 2, 1, None, True),
    "a-cancel-while-the-group-ends": ("block", "again", asyncio.CancelledError, 2, 2, ("again",), True),
    "refused": ("block", "refused", asyncio.CancelledError, 1, 1, ("why-K14d",), False),
}


@pytest.mark.parametrize("case", CANCELS)
def test_a_cancel_while_asyncio_makes_a_child_ends_its_group_and_comes_out_of_start(made, monkeypatch, case) -> None:
    """A cancel while asyncio makes the child, which asyncio takes by killing the child alone and leaving its group,
    waits for the child (K14d): start ends its group as the SSH runner does and raises the last cancel, its count and
    message as asyncio's, so a bound whose block ends at start still comes out a TimeoutError (review 417's M1)."""
    from claude_vm.ssh import runner

    shape, way, raised, seen_count, end_count, message, ended = CANCELS[case]
    child, gate, handed, ends, seen = types.SimpleNamespace(pid=4242, returncode=None), {}, [], [], {}

    async def making(*argv, **given):
        gate["reached"].set()
        await gate["released"].wait()
        if way == "refused":
            raise FileNotFoundError(errno.ENOENT, "no such program")
        return child

    async def reaping(process, caught=None) -> None:
        gate["ending"].set()
        await gate["ended"].wait()
        ends.append(("reaped", process.pid))

    async def started():
        null = asyncio.subprocess.DEVNULL
        try:
            return await children.start(made, ["true"], children.GROUP, {}, null, null, null, children.PROGRAM)
        except asyncio.CancelledError as error:
            seen.update(count=asyncio.current_task().cancelling(), message=error.args)
            raise

    async def call() -> None:
        if shape == "wait_for":
            handed.append(await asyncio.wait_for(started(), 0.01 if way == "timeout" else None))
            return
        async with asyncio.timeout(None) as bound:
            gate["bound"] = bound
            handed.append(await started())

    async def until(task: asyncio.Task, count: int) -> None:
        while task.cancelling() < count:
            await asyncio.sleep(0)

    async def cancelled() -> asyncio.Task:
        gate.update({name: asyncio.Event() for name in ("reached", "released", "ending", "ended")})
        task = asyncio.ensure_future(call())
        async with asyncio.timeout(10):
            await driven(task)
        return task

    async def driven(task: asyncio.Task) -> None:
        await gate["reached"].wait()
        if way in ("timeout", "twice") and shape == "block":
            gate["bound"].reschedule(asyncio.get_running_loop().time())
            await until(task, 1)
        if way != "timeout":
            task.cancel("why-K14d")
        await until(task, 2 if way == "twice" else 1)
        if way == "again":
            gate["released"].set()
            await gate["ending"].wait()
            task.cancel("again")
            await until(task, 2)
        gate["released"].set()
        gate["ended"].set()
        await asyncio.wait([task])

    monkeypatch.setattr(asyncio, "create_subprocess_exec", making)
    monkeypatch.setattr(runner, "_kill", lambda process, signum=signal.SIGKILL: ends.append(("killed", process.pid)))
    monkeypatch.setattr(runner, "_reaped", reaping)
    task = asyncio.run(cancelled())
    assert children.live(made) == [] and handed == []
    if raised is TimeoutError:
        assert type(task.exception()) is TimeoutError
    else:
        assert task.cancelled()
    assert (seen["count"], task.cancelling()) == (seen_count, end_count)
    assert message is None or seen["message"] == message
    assert ends == ([("killed", 4242), ("reaped", 4242)] if ended else [])


# How long the loop may go without a beat while a child is stopped, and when the watchdog ends the child, which frees
# a loop held till the child's end.
BEAT_GAP = 1.0
FREED_AFTER = 5.0


def test_the_loop_runs_on_while_a_child_start_made_is_stopped(made) -> None:
    """A child children.start made, its group sent SIGTTOU: the loop beats on, every 0.05 s for 2 s, while the child
    stays stopped. asyncio's own watcher on macOS with 3.14.7 to 3.14.9 hands the loop a reap at a stop and holds it
    till the child ends, so start makes its watcher children.StopTakingWatcher there: a watchdog thread kills a child a
    held loop waits on after FREED_AFTER, and the failure says how long the loop went without a beat (card C43)."""
    seen: dict = {}

    async def run() -> None:
        argv = [sys.executable, "-I", "-c", WAITS]
        process = await children.start(
            made, argv, children.GROUP, dict(os.environ), PIPE, DEVNULL, DEVNULL, children.SSH
        )
        done = threading.Event()

        def watchdog() -> None:
            if done.wait(0.5):
                return
            seen["read at 0.5 s"] = children.stopped_by(process.pid)
            seen["ps at 0.5 s"] = _state(process.pid)
            if not done.wait(FREED_AFTER):
                seen["killed by the watchdog"] = True
                with contextlib.suppress(ProcessLookupError):
                    os.kill(process.pid, signal.SIGKILL)

        thread = threading.Thread(target=watchdog, name="c43-watchdog", daemon=True)
        try:
            os.killpg(process.pid, signal.SIGTTOU)
            thread.start()
            beats = [time.monotonic()]
            while beats[-1] - beats[0] < 2:
                await asyncio.sleep(0.05)
                beats.append(time.monotonic())
            longest = max(later - earlier for earlier, later in itertools.pairwise(beats))
            seen["longest without a beat"] = round(longest, 3)
            seen["read at the end"] = children.stopped_by(process.pid)
        finally:
            done.set()
            thread.join()
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            seen["status"] = await process.wait()

    asyncio.run(run())
    said = f"card C43, the loop at a child's stop: {json.dumps({**seen, **_where()})}"
    assert seen["longest without a beat"] < BEAT_GAP and "killed by the watchdog" not in seen, said
    assert seen["read at 0.5 s"] == seen["read at the end"] == signal.SIGTTOU, said


# The loop's own watcher, as asyncio's loop of 3.14 keeps it: what children.watching replaces, by its class's name.
class _ThreadedChildWatcher:
    pass


class _PidfdChildWatcher:
    pass


@pytest.mark.parametrize(
    ("platform", "release", "in_a_thread", "holds"),
    [
        ("darwin", (3, 13, 17), True, False),
        ("darwin", (3, 14, 6), True, False),
        ("darwin", (3, 14, 7), False, True),
        ("darwin", (3, 14, 9), False, True),
        ("darwin", (3, 14, 10), False, False),
        ("linux", (3, 13, 17), False, False),
        ("linux", (3, 14, 6), False, False),
        ("linux", (3, 14, 7), False, False),
        ("linux", (3, 14, 9), False, False),
        ("linux", (3, 14, 10), False, False),
    ],
)
def test_asyncio_s_watcher_reaps_on_a_thread_of_its_own_or_holds_the_loop_at_a_stop_only_on_macos(
    platform, release, in_a_thread, holds
) -> None:
    """macOS's threaded watcher reaps on its thread before 3.14.7 (ssh/'s _caught then never looks) and hands the
    loop a reap at a stop from 3.14.7 until 3.14.10 (start then installs StopTakingWatcher); Linux's pidfd watcher
    reaps on the loop and takes no stop, on every release (card C43)."""
    assert children.reaps_in_a_thread(platform, release) is in_a_thread
    assert children.holds_the_loop_at_a_stop(platform, release) is holds


@pytest.mark.parametrize(
    ("holds", "found", "replaced"),
    [
        (True, _ThreadedChildWatcher, True),
        (True, _PidfdChildWatcher, False),
        (True, None, False),
        (False, _ThreadedChildWatcher, False),
    ],
)
def test_watching_makes_the_loop_s_watcher_its_own_only_where_asyncio_s_holds_the_loop_at_a_stop(
    holds, found, replaced, monkeypatch
) -> None:
    """watching makes a loop's watcher a StopTakingWatcher where HOLDS_THE_LOOP_AT_A_STOP (macOS with 3.14.7 to 3.14.9)
    and the loop's is asyncio's threaded one; leaves any other, and a loop with none (3.13's, whose watcher is the
    policy's), as it is (card C43)."""
    assert children.HOLDS_THE_LOOP_AT_A_STOP is children.holds_the_loop_at_a_stop(sys.platform, sys.version_info[:3])
    monkeypatch.setattr(children, "HOLDS_THE_LOOP_AT_A_STOP", holds)
    loop = types.SimpleNamespace() if found is None else types.SimpleNamespace(_watcher=found())
    before = getattr(loop, "_watcher", None)
    children.watching(loop)  # type: ignore[arg-type]
    after = getattr(loop, "_watcher", None)
    assert isinstance(after, children.StopTakingWatcher) is replaced
    assert replaced or after is before
    children.watching(loop)  # type: ignore[arg-type]
    assert getattr(loop, "_watcher", None) is after


def test_start_makes_asyncio_s_threaded_watcher_a_stop_taking_one_where_it_would_hold_the_loop(
    made, monkeypatch
) -> None:
    """children.start, where HOLDS_THE_LOOP_AT_A_STOP and the running loop's watcher is asyncio's own
    _ThreadedChildWatcher, as on macOS with 3.14.7 to 3.14.9: the loop's watcher is then a StopTakingWatcher, and the
    child is waited on by its thread, aw-waitid-<pid>; on every system whose loop keeps a watcher of its own, 3.14 on
    (card C48)."""
    monkeypatch.setattr(children, "HOLDS_THE_LOOP_AT_A_STOP", True)
    seen: dict = {}

    async def run() -> None:
        loop = asyncio.get_running_loop()
        if not hasattr(loop, "_watcher"):
            seen["no watcher of the loop's own"] = True
            return
        from asyncio import unix_events

        loop._watcher = unix_events._ThreadedChildWatcher()  # type: ignore[attr-defined]
        argv = [sys.executable, "-I", "-c", WAITS]
        process = await children.start(
            made, argv, children.GROUP, dict(os.environ), PIPE, DEVNULL, DEVNULL, children.SSH
        )
        try:
            seen["watcher"] = type(loop._watcher).__name__  # type: ignore[attr-defined]
            names = [one.name for one in threading.enumerate()]
            seen["waited by"] = [name for name in names if name == f"aw-waitid-{process.pid}"]
        finally:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            seen["killed"] = await asyncio.wait_for(process.wait(), 30)
        seen["pid"] = process.pid

    asyncio.run(run())
    if seen.get("no watcher of the loop's own"):
        pytest.skip("the loop keeps no watcher of its own: 3.13's is the policy's")
    pid = seen.pop("pid")
    assert seen == {
        "watcher": "StopTakingWatcher",
        "waited by": [f"aw-waitid-{pid}"],
        "killed": -signal.SIGKILL,
    }, {**seen, **_where()}


def test_the_stop_taking_watcher_takes_a_stop_that_wakes_it_once_and_hands_the_loop_one_reap(monkeypatch) -> None:
    """StopTakingWatcher._wait, os.waitid faked as macOS gives it: the wait for the end (WEXITED | WNOWAIT) is woken by
    a stop until the stop is taken (WSTOPPED | WCONTINUED | WNOHANG), then by the exit. The stop is taken once, between
    the two waits, and the loop is handed the reap once; a watcher that never takes the stop would spin, its thread
    woken by the same stop again and again (card C48)."""
    pid = 4_194_304
    real = os.waitid
    asked: list[int] = []
    stopped = [True]
    end = os.WEXITED | os.WNOWAIT
    take = os.WSTOPPED | os.WCONTINUED | os.WNOHANG

    def waitid(idtype: int, ident: int, options: int) -> object:
        if ident != pid:
            return real(idtype, ident, options)
        asked.append(options)
        if len(asked) > 8:
            raise ChildProcessError(errno.ECHILD, "the fake's bound: the watcher went on waiting")
        if options == end:
            return types.SimpleNamespace(si_pid=pid, si_code=os.CLD_STOPPED if stopped[0] else os.CLD_EXITED)
        assert options == take, f"waitid asked with {options:#x}"
        was, stopped[0] = stopped[0], False
        return types.SimpleNamespace(si_pid=pid, si_code=os.CLD_STOPPED) if was else None

    monkeypatch.setattr(os, "waitid", waitid)
    handed: list[tuple[object, ...]] = []
    loop = types.SimpleNamespace(call_soon_threadsafe=lambda *each: handed.append(each))

    def callback(*_: object) -> None:
        pass

    children.StopTakingWatcher()._wait(loop, pid, callback, ("transport",))  # type: ignore[arg-type]
    assert asked == [end, take, end]
    assert handed == [(children.StopTakingWatcher._reap, pid, callback, ("transport",))]


def test_the_stop_taking_watcher_hands_the_loop_each_end_and_no_stop_holds_it(made) -> None:
    """children.StopTakingWatcher made the loop's watcher, as start makes it on macOS with 3.14.7 to 3.14.9: a child
    stopped by SIGTTOU, read so by stopped_by while the loop beats on, continued, then killed, ends with -9, and one
    that exits 3 with 3, each waited for in a thread of the watcher's own; on any system whose loop keeps a watcher of
    its own, 3.14 on (card C43)."""
    seen: dict = {}

    async def run() -> None:
        loop = asyncio.get_running_loop()
        if not hasattr(loop, "_watcher"):
            seen["no watcher of the loop's own"] = True
            return
        loop._watcher = children.StopTakingWatcher()  # type: ignore[attr-defined]
        argv = [sys.executable, "-I", "-c", WAITS]
        process = await children.start(
            made, argv, children.GROUP, dict(os.environ), PIPE, DEVNULL, DEVNULL, children.SSH
        )
        try:
            seen["threads"] = sorted(one.name for one in threading.enumerate() if one.name.startswith("aw-waitid-"))
            os.killpg(process.pid, signal.SIGTTOU)
            beats = [time.monotonic()]
            while beats[-1] - beats[0] < 1:
                await asyncio.sleep(0.05)
                beats.append(time.monotonic())
            seen["held"] = max(later - earlier for earlier, later in itertools.pairwise(beats)) >= BEAT_GAP
            seen["read"] = children.stopped_by(process.pid)
            os.kill(process.pid, signal.SIGCONT)
            deadline = time.monotonic() + 30
            while children.stopped_by(process.pid) is not None and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
            process.kill()
            seen["killed"] = await asyncio.wait_for(process.wait(), 30)
        finally:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), 5)
        exits = [sys.executable, "-I", "-c", "raise SystemExit(3)"]
        exiting = await children.start(
            made, exits, children.GROUP, dict(os.environ), PIPE, DEVNULL, DEVNULL, children.SSH
        )
        seen["exited"] = await asyncio.wait_for(exiting.wait(), 30)
        seen["pid"] = process.pid

    asyncio.run(run())
    if seen.get("no watcher of the loop's own"):
        pytest.skip("the loop keeps no watcher of its own: 3.13's is the policy's")
    pid = seen.pop("pid")
    assert seen == {
        "threads": [f"aw-waitid-{pid}"],
        "held": False,
        "read": signal.SIGTTOU,
        "killed": -signal.SIGKILL,
        "exited": 3,
    }, {**seen, **_where()}


SLEEPS = [sys.executable, "-c", "import time; time.sleep(60)"]
STOPS = (signal.SIGTTIN, signal.SIGTTOU)


def _stoppable() -> None:
    """In a child, before it starts: the interrupts at their defaults (harness._default_signals), and the two stops the
    route test sends at theirs and unblocked, whatever its worker ignored or its thread held: a child Popen starts keeps
    both (review/code/C48-C49.md 4). Only signal calls, safe beside xdist's thread."""
    _default_signals()
    for signum in STOPS:
        signal.signal(signum, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, STOPS)


def _unasked(pid: int) -> dict:
    """Why a stop sent to pid's group may not have read as asking: pid's state as ps gives it, stopped_by's read, and
    this worker's own dispositions of the two stops and its thread's mask, which a child it starts may keep."""
    return {
        "ps": _state(pid),
        "stopped_by": children.stopped_by(pid),
        "dispositions": {SIGNAL_NAMES[signum]: str(signal.getsignal(signum)) for signum in STOPS},
        "mask": sorted(SIGNAL_NAMES.get(int(one), str(one)) for one in signal.pthread_sigmask(signal.SIG_BLOCK, ())),
        **_where(),
    }


def test_route_s_ssh_in_a_group_of_its_own_is_watched_and_said_asking_and_one_in_this_group_is_not(
    made, monkeypatch
) -> None:
    # route.py's ssh, which the new engine starts in a process group of its own (process_group=0) and start never
    # starts, is stopped by a question at the terminal as the registry's children are (review/code/C23.md 2); one of
    # today's callers, in this process's group, is not the run's to watch.
    monkeypatch.setattr(route, "_OVER", threading.Event())
    leading = route._started(SLEEPS, process_group=0, preexec_fn=_stoppable)  # only signal, safe beside xdist's thread
    alone = route._started(SLEEPS)
    ours = (leading, alone)

    def watched() -> list[children.Child]:
        return [child for child in children.watched(made) if child.process in ours]

    def asking() -> list[tuple[children.Child, int]]:
        return [(child, signum) for child, signum in children.asking(made) if child.process in ours]

    try:
        child = children.Child(children.SSH, leading, os.path.basename(sys.executable))
        assert leading in route.leading() and alone not in route.leading()
        assert watched() == [child]
        assert asking() == []
        for signum in (signal.SIGTTIN, signal.SIGTTOU):
            os.killpg(leading.pid, signum)
            deadline = time.monotonic() + 30
            while asking() != [(child, signum)]:
                assert time.monotonic() < deadline, (
                    f"route.py's ssh never read as asking at {SIGNAL_NAMES[signum]}",
                    _unasked(leading.pid),
                )
                time.sleep(0.02)
            os.kill(leading.pid, signal.SIGCONT)
            while asking():
                assert time.monotonic() < deadline, ("route.py's ssh never going on", _unasked(leading.pid))
                time.sleep(0.02)
    finally:
        for process in ours:
            process.kill()
            process.wait()
            route._forget(process)
    assert watched() == [] and leading not in route.leading()


def test_a_kill_s_handler_reads_route_s_ssh_without_the_lock_its_own_thread_may_hold(made) -> None:
    """A Ctrl-Z's handler (the terminal's hold) and a SIGHUP's or a SIGTERM's (the ladder's, whose end of the tree
    remembers it first inside its own hold of the interrupts: _held, children.opening, children.outliving and the
    process table, as the ladder's remember does on one made without its loop, and the watch's children.watched) run in
    the run's thread wherever it is, inside route.py's lock too, which the watch once took every ASKING_POLL. One that
    took the lock there waited for itself for good, its machine's lock held (C39, B33, review 120). Here a SIGTERM
    lands while this thread holds the lock; an alarm ends a wait for good."""

    class WaitedForItself(Exception):
        pass

    def alarm(_signum: int, _frame: object) -> None:
        raise WaitedForItself

    ladder = object.__new__(attached._Ladder)
    ladder.remembered, ladder.blind, ladder.holding, ladder.noted = {}, [], 0, []
    handled: list[tuple[list[int], list[children.Child]]] = []

    def killed(_signum: int, _frame: object) -> None:
        ladder.remember()
        handled.append((children.opening(), children.watched(made)))

    taken = ((signal.SIGTERM, killed), (signal.SIGALRM, alarm))
    found = {signum: signal.signal(signum, handler) for signum, handler in taken}
    signal.setitimer(signal.ITIMER_REAL, 5)
    try:
        with route._LIVE_LOCK:
            signal.raise_signal(signal.SIGTERM)
    except WaitedForItself:
        pytest.fail("the kill's handler waited for route.py's lock, which its own thread held, for good")
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        for signum, handler in found.items():
            signal.signal(signum, handler)
    assert handled == [([], [])] and ladder.blind == [], (handled, ladder.blind)


# ---------------------------------------------------------------- the rules ----

# The helper's modules, said of each below.
HELPER_MODULE = "a module of the helper's, a program for a machine run by the machine's own python3 and never imported"
HELPER_MODULE += " by a run"
# The modules of the new engine's code that start a child process, each with why: the SSH runner starts its ssh
# children through children.start too. route.py, which opens and checks the hop to a host's VMs, is today's and lies
# outside it.
STARTERS = {
    "lib/claude_vm/runs/children.py": "the one way a run starts a child",
    "lib/claude_vm/fleet/editor.py": "the person's own editor (VISUAL, EDITOR or vi) for settings edit and vault, in"
    " the foreground at their terminal, in edited alone: no run's child, so no job's marker, and started while no lock"
    " is held, every descriptor but its standard streams closed, and waited for before anything is written; by"
    " os.posix_spawnp, so that Ctrl-C and Ctrl-\\ are ignored here from before the start and at their defaults in"
    " the editor from its exec, with no preexec_fn (tests/unit/test_aw_vault_verb.py)",
    "lib/claude_vm/guest/helper/clones.py": "the helper's verb clones, a program for a machine run by the machine's own"
    " python3 and never imported by a run: its git commands, in git_run alone, each in a process group of its own"
    " (tests/unit/test_aw_clones.py)",
    "lib/claude_vm/guest/helper/keylines.py": "the helper's verb keylines-files, a program for a machine run by the"
    " machine's own python3 as root and never imported by a run: sshd -T, in files alone, on /dev/null with a minimal"
    " environment and a timeout (tests/unit/test_aw_keylines.py)",
    "lib/claude_vm/guest/helper/account.py": "the helper's verbs account-*, a program for a machine run by the"
    " machine's own python3 as root and never imported by a run: sshd -T, useradd, usermod, visudo, sudo -l,"
    " journalctl, ss, loginctl and userdel, in _run alone, on /dev/null with a minimal environment and a timeout"
    " (tests/unit/test_aw_automation_account.py, molecule/account/)",
    "lib/claude_vm/guest/helper/signin.py": "the helper's verbs signin-*, a program for a machine run by the machine's"
    " own python3 and never imported by a run: ps -ww in _claude alone, and the sign-in's REAPER in _started alone, in"
    " a session of its own on /dev/null, which starts claude and outlives the verb by design, the keeper's attempt"
    " being the add-on's (tests/unit/test_aw_signin_keeper.py)",
    "lib/claude_vm/guest/helper/agent_warehouse.py": HELPER_MODULE
    + ": ps, where /proc cannot say a process's command line (tests/unit/test_aw_handoff.py)",
    "lib/claude_vm/guest/helper/claude_config_info.py": HELPER_MODULE
    + ": the machine's claude, asked its plugins (tests/unit/test_aw_handoff.py)",
    "lib/claude_vm/guest/helper/claude_sessions_info.py": HELPER_MODULE
    + ": the machine's claude, asked its version, and a pool of readers forked from the module"
    " (tests/unit/test_aw_handoff.py)",
    "lib/claude_vm/guest/helper/status_probe.py": HELPER_MODULE
    + ": the probe's reads, each a program of the machine's (tests/unit/test_status_vms.py)",
    "lib/claude_vm/guest/helper/basic.py": "the helper's stand-in of Ansible's AnsibleModule, a program for a"
    " machine run by the machine's own python3 (or this computer's, as a run's child, for code's reads here) and"
    " never imported by a run: a module's commands, in AnsibleModule.run_command alone (tests/unit/test_aw_handoff.py)",
    "lib/claude_vm/engine/mcp.py": "aw mcp's children, which no run starts: claude mcp, git and the interpreter's"
    " check of the MCP SDK, each on /dev/null and waited for, with no job or lock held"
    " (tests/unit/test_aw_mcp_register.py)",
    "lib/claude_vm/cli/mcp_runs.py": "the agents' server's children, which no run starts: aw <verb> --detach, whose"
    " run makes its own job and marks its own children, and aw host --json and aw cancel, each in a session of its"
    " own on /dev/null with the signals at their defaults (tests/unit/test_aw_mcp_jobs.py)",
    "lib/claude_vm/control/job/main.py": "a job's children in its own unit on the control VM, which no run of the"
    " engine's starts: its work's, each in a session of its own on /dev/null without the unit's descriptors, which the"
    " job's ladder ends, and ssh -O exit on its own masters at its end, waited for within MASTER_WAIT"
    " (tests/unit/test_control_job.py)",
    "lib/claude_vm/control/client/transport.py": "the client's session with its controller, which no run starts"
    " (§16.11): one a call in Session.open, an argument list in a group of its own speaking on its pipes, its standard"
    " input closed and waited for, or its group ended within END_MOST at a stop; its master is route._run's"
    " (tests/unit/test_control_client.py)",
    "lib/claude_vm/control/service/starter.py": "systemctl show, by the service on the control VM, which no run starts:"
    " an argument list on /dev/null, with no job or lock held, waited for within WAIT"
    " (tests/unit/test_control_job.py)",
    "lib/claude_vm/control/service/page/guard.py": "tailscale whois --json, by the service on the control VM for the"
    " page's guard, which no run starts: an argument list on /dev/null, with no job or lock held, killed past its"
    " output's bound or its wait and waited for (tests/unit/test_control_page.py)",
    "lib/claude_vm/fleet/vaultkey.py": "the person's vault_key_command, in _ran alone, for every opener of the vault,"
    " verbs that are no run among them: an argument list, with no terminal in a session of its own on /dev/null, at"
    " the run's terminal in a group of its own made its foreground, the signals at their defaults, every descriptor"
    " but its standard streams closed, and ended with everything it started at its limit"
    " (tests/unit/test_aw_fleet_vaultkey.py)",
    "lib/claude_vm/fleet/export.py": "init --export's one git, in work_tree alone, which no run starts (nor does"
    " control sync, whose collection of a control VM's export asks it too): rev-parse --show-toplevel from the target's"
    " folder, as engine/mcp.py reads a project's, an argument list on /dev/null"
    " with no GIT_ variable, every descriptor but its standard streams closed (the fleet's lock among them), and"
    " waited for (tests/unit/test_aw_fleet_export.py)",
    "lib/claude_vm/control/updater/updater.py": "the updater's children, root's on a control VM, which no run starts"
    " and which imports nothing of the engine: git, ssh-keygen through git, uv, a release's Python, systemctl and nft,"
    " in _call alone, each an argument list on /dev/null with an environment of its own and a time limit, waited for"
    " (tests/unit/test_control_updater.py)",
    "lib/claude_vm/control/keys/slots.py": "the machine slot's children, root's on a control VM, which no run starts:"
    " systemd-creds has-tpm2 and encrypt and systemctl daemon-reload, in _run alone, each an argument list whose"
    " standard input is empty but encrypt's, the slot's secret, with a time limit, waited for"
    " (tests/unit/test_control_slots.py)",
    "lib/claude_vm/control/service/push.py": "systemd-creds encrypt, root's on a control VM as the controller's role"
    " makes the push's signing key, which no run starts: in made alone, an argument list whose standard input is the"
    " key, with a time limit, waited for (tests/unit/test_control_push.py)",
    "lib/claude_vm/control/handover.py": "tailscale, root's on a control VM at the hand-over, which no run starts:"
    " status, up, logout and serve in _ran alone, each an argument list whose standard input is empty but up's, the"
    " single-use key, with a time limit, waited for (tests/unit/test_control_handover.py)",
    "lib/claude_vm/control/keys/relay.py": "ssh-add, the key holder's on a control VM, which no run starts: in"
    " Agent._add alone, an argument list with an environment of its own, in a session of its own with no terminal, the"
    " fleet key on its standard input and nothing on it else, with a time limit, waited for"
    " (tests/unit/test_control_relay.py)",
}
# What starts a child process, by the name it is imported under: each of subprocess's and asyncio's ways, the os
# module's and posix's under it, pty's spawn, the fork and exec under subprocess, a browser's opener, a pool of
# processes or multiprocessing's, which fork by default on Linux before 3.14, and the standard library's own starts
# that it lists (review/code/C26.md 2): `file` (platform.architecture), `uname -p` (platform.processor, and
# platform.platform and platform.uname, which ask it), ldconfig or a compiler (ctypes.util.find_library), ip or
# ifconfig (uuid.getnode, and uuid.uuid1, which asks it), a pager (pydoc), a command's IMAP (imaplib.IMAP4_stream),
# and pip (ensurepip, venv). Not every start there is: a new one's place in the standard library is added here.
STARTS = {
    "subprocess.Popen",
    "subprocess.run",
    "subprocess.call",
    "subprocess.check_call",
    "subprocess.check_output",
    "subprocess.getoutput",
    "subprocess.getstatusoutput",
    "asyncio.create_subprocess_exec",
    "asyncio.create_subprocess_shell",
    "asyncio.subprocess.create_subprocess_exec",
    "asyncio.subprocess.create_subprocess_shell",
    "os.system",
    "os.popen",
    "os.posix_spawn",
    "os.posix_spawnp",
    "pty.spawn",
    "concurrent.futures.ProcessPoolExecutor",
    "concurrent.futures.process.ProcessPoolExecutor",
    "_posixsubprocess.fork_exec",
    "platform.architecture",
    "platform.processor",
    "platform.platform",
    "platform.uname",
    "ctypes.util.find_library",
    "uuid.getnode",
    "uuid.uuid1",
    "imaplib.IMAP4_stream",
}
STARTS_PREFIXES = ("os.spawn", "multiprocessing.", "posix.", "webbrowser.", "pydoc.", "ensurepip.", "venv.")
# The modules that start a child, which a name built at run time could reach: imported by a name (importlib's, or
# __import__), or an attribute of one asked of getattr. The new engine imports none of them so, and asks none so.
STARTING_MODULES = {
    "subprocess",
    "asyncio",
    "asyncio.subprocess",
    "os",
    "posix",
    "pty",
    "multiprocessing",
    "concurrent.futures",
    "_posixsubprocess",
    "webbrowser",
    "platform",
    "ctypes.util",
    "uuid",
    "imaplib",
    "pydoc",
    "ensurepip",
    "venv",
}
# What starts a child by its name on any object: a loop's own, and the two names under any alias of their module.
STARTS_ANYWHERE = {"Popen", "create_subprocess_exec", "create_subprocess_shell", "subprocess_exec", "subprocess_shell"}
# What forks a process with no exec after it.
FORKS = {"os.fork", "os.forkpty", "pty.fork", "posix.fork", "posix.forkpty"}
# The modules that fork with no exec, each with why: programs for a machine, which hold no lock.
FORKERS = {
    "lib/claude_vm/guest/helper/claude_sessions_info.py": HELPER_MODULE
    + ": its readers, forked from it since Ansible's zip cannot be imported afresh",
    "lib/claude_vm/guest/helper/status_probe.py": HELPER_MODULE
    + ": the child that becomes the machine's user for its reads",
}


def _code() -> list[Path]:
    """The new engine's code: every Python file of its subpackages and its modules (secret.py), and tools/aw."""
    wanted = [where for name in NEW_MODULES for where in (f"lib/claude_vm/{name}", f"lib/claude_vm/{name}.py")]
    found = [path for path in repo_files(*wanted, untracked=True)]
    return [*(path for path in found if path.suffix == ".py"), AW]


def _names(tree: ast.AST) -> dict[str, str]:
    """Each name a module's imports bind, with the dotted name it stands for."""
    names: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                # `import a.b` binds a; `import a.b as c` binds c to a.b.
                bound = alias.name if alias.asname else alias.name.split(".")[0]
                names[alias.asname or bound] = bound
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return names


def _dotted(node: ast.AST, names: dict[str, str]) -> str | None:
    """The dotted name an attribute or a name stands for, its head read through the imports; None for anything else."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return ".".join([names.get(node.id, node.id), *reversed(parts)])


def _starts(text: str) -> list[str]:
    """Each place source starts a child process, by its line."""
    tree = ast.parse(text)
    names, found = _names(tree), []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Attribute, ast.Name)):
            continue
        dotted = _dotted(node, names) or ""
        last = node.attr if isinstance(node, ast.Attribute) else node.id
        if dotted in STARTS or dotted.startswith(STARTS_PREFIXES) or last in STARTS_ANYWHERE:
            found.append(f"line {node.lineno}: {dotted or last}")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        called = _dotted(node.func, names) or ""
        first = node.args[0]
        if called in ("importlib.import_module", "__import__"):
            if isinstance(first, ast.Constant) and first.value in STARTING_MODULES:
                found.append(f"line {node.lineno}: {first.value} imported by its name")
        elif called == "getattr" and (module := _dotted(first, names) or "") in STARTING_MODULES:
            if not _a_constant_s_name(module, node.args[1] if len(node.args) > 1 else None):
                found.append(f"line {node.lineno}: an attribute of {module} by its name")
    return found


def _a_constant_s_name(module: str, name: ast.expr | None) -> bool:
    """Whether name is a constant's, written out in capitals and no starter: getattr(os, "O_NOFOLLOW", 0) for a flag
    a system may lack, which starts nothing."""
    if not isinstance(name, ast.Constant) or not isinstance(name.value, str):
        return False
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name.value):
        return False
    dotted = f"{module}.{name.value}"
    return not (dotted in STARTS or dotted.startswith(STARTS_PREFIXES) or name.value in STARTS_ANYWHERE)


def _forks(text: str) -> list[str]:
    """Each place source forks with no exec: os.fork, os.forkpty, pty.fork, and a fork start method or context."""
    tree = ast.parse(text)
    names, found = _names(tree), []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Attribute, ast.Name)) and _dotted(node, names) in FORKS:
            found.append(f"line {node.lineno}: {_dotted(node, names)}")
        called = (_dotted(node.func, names) or "").rsplit(".", 1)[-1] if isinstance(node, ast.Call) else ""
        if called in ("set_start_method", "get_context"):
            given = [*node.args[:1], *(keyword.value for keyword in node.keywords if keyword.arg == "method")]
            if any(isinstance(each, ast.Constant) and each.value == "fork" for each in given):
                found.append(f"line {node.lineno}: a fork start method")
            elif any(not isinstance(each, ast.Constant) for each in given):
                found.append(f"line {node.lineno}: a start method from a name")
    return found


def _closes_no_fds(text: str) -> list[str]:
    """Each call that passes close_fds anything but True, a constant: a false one, a name or an expression, or one in a
    mapping spread into the call."""
    found = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "close_fds" and not (
                    isinstance(keyword.value, ast.Constant) and keyword.value.value is True
                ):
                    found.append(f"line {node.lineno}: close_fds={ast.unparse(keyword.value)}")
        elif isinstance(node, ast.Dict):
            if any(isinstance(key, ast.Constant) and key.value == "close_fds" for key in node.keys):
                found.append(f"line {node.lineno}: close_fds in a mapping")
    return found


def _as_it_was(flag: ast.expr, call: ast.Call) -> bool:
    """Whether a dup2's inheritable flag is the one its target has already, get_inheritable of the same descriptor, as
    runs/live.py points a broken pipe's standard output at /dev/null: the copy no more inheritable than the descriptor
    it replaces, so nothing is handed to a child that it was not handed before."""
    return (
        isinstance(flag, ast.Call)
        and getattr(flag.func, "attr", getattr(flag.func, "id", "")) == "get_inheritable"
        and len(flag.args) == 1
        and len(call.args) >= 2
        and ast.dump(flag.args[0]) == ast.dump(call.args[1])
    )


def _hands_over(text: str) -> list[tuple[int, str]]:
    """Each place source names pass_fds, or makes a descriptor inheritable, by its line."""
    found = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.keyword) and node.arg == "pass_fds":
            found.append((node.value.lineno, "pass_fds="))
        elif isinstance(node, ast.arg) and node.arg == "pass_fds":
            found.append((node.lineno, "a parameter pass_fds"))
        elif isinstance(node, ast.Name) and node.id == "pass_fds":
            found.append((node.lineno, "pass_fds"))
        elif isinstance(node, ast.Attribute) and node.attr == "pass_fds":
            found.append((node.lineno, ".pass_fds"))
        elif (
            isinstance(node, ast.Call)
            and getattr(node.func, "attr", getattr(node.func, "id", "")) == "set_inheritable"
            and not (node.args and isinstance(node.args[-1], ast.Constant) and node.args[-1].value is False)
        ):
            found.append((node.lineno, "set_inheritable"))
        elif isinstance(node, ast.Constant) and node.value == "pass_fds":
            # A mapping's key, a subscript's, setdefault's or getattr's: a pass_fds spread into a starter with **.
            found.append((node.lineno, "'pass_fds'"))
        elif (
            isinstance(node, ast.Call)
            and getattr(node.func, "attr", getattr(node.func, "id", "")) == "dup2"
            and not any(
                keyword.arg == "inheritable"
                and (
                    (isinstance(keyword.value, ast.Constant) and keyword.value.value is False)
                    or _as_it_was(keyword.value, node)
                )
                for keyword in node.keywords
            )
        ):
            # os.dup2 makes the copy inheritable unless told not to, or told to keep the flag its target has.
            found.append((node.lineno, "dup2"))
        elif isinstance(node, (ast.Attribute, ast.Name)) and (
            node.attr if isinstance(node, ast.Attribute) else node.id
        ) in ("F_SETFD", "F_DUPFD", "pipe2"):
            # A descriptor's close-on-exec cleared, a copy made without it, or a pipe made with what flags say.
            found.append((node.lineno, node.attr if isinstance(node, ast.Attribute) else node.id))
    return found


# Where a descriptor is handed to a child on purpose, by module and function: children.start's pass_fds; and the
# descriptor the agents' server hands the run it starts for the line with a sign-in's code (card I8), from the pipe the
# server's started makes, through _started and _child to its starter, and by the starter's detach through
# start_detached's pass_fds to _in_a_session, which refuses a lock's (card I8a). Each that takes a descriptor to hand on
# takes it as pass_fds, by its name alone (card I8b), so that a pass_fds given by outlive or start_guard, or by a new
# caller of start_detached, _started or _child, is one this scan finds; detach takes none, but hands on what handing
# finds in its env, a pipe's write end, which _in_a_session refuses were it a lock's.
HANDING = {
    "lib/claude_vm/runs/children.py": ("start", "_in_a_session", "start_detached"),
    "lib/claude_vm/runs/detached.py": ("detach",),
    "lib/claude_vm/cli/mcp_runs.py": ("_child", "_started", "started"),
    "lib/claude_vm/guest/layer1.py": ("_child",),
}


def _in_start(text: str, names: tuple[str, ...] = ("start",)) -> set[int]:
    """The lines of the module-level functions of text named names, each found once."""
    found = [
        node
        for node in ast.parse(text).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names
    ]
    assert sorted(node.name for node in found) == sorted(names), names
    return {line for node in found for line in range(node.lineno, (node.end_lineno or node.lineno) + 1)}


def _rel(path: Path) -> str:
    return str(path.relative_to(REPO))


# How many starts each of these rows of STARTERS holds, each a call its reason names: one more is a child the row would
# let through unseen (review 470 L2).
STARTS_COUNTED = {
    "lib/claude_vm/control/job/main.py": 2,
    "lib/claude_vm/control/service/starter.py": 1,
    "lib/claude_vm/control/client/transport.py": 1,
    "lib/claude_vm/control/service/page/guard.py": 1,
    "lib/claude_vm/control/service/push.py": 1,
}


def test_a_child_process_is_started_only_through_children_py() -> None:
    code = _code()
    assert REPO / "lib" / "claude_vm" / "runs" / "children.py" in code, code
    assert REPO / "lib" / "claude_vm" / "secret.py" in code, code
    found = {
        rel: where
        for path in code
        if ((rel := _rel(path)) not in STARTERS or rel in STARTS_COUNTED)
        and (where := _starts(path.read_text()))
        and len(where) != STARTS_COUNTED.get(rel)
    }
    assert found == {}, "a child of a run is started by runs/children.py's start, the SSH runner's too"
    assert all(reason.strip() for reason in STARTERS.values()) and set(STARTS_COUNTED) <= set(STARTERS)


def test_close_fds_is_never_turned_off() -> None:
    found = {_rel(path): where for path in _code() if (where := _closes_no_fds(path.read_text()))}
    assert found == {}, "a child of a run has every descriptor closed but those it is handed"


def test_no_process_is_forked_without_an_exec() -> None:
    # A forked child keeps every descriptor, a lock's among them, until it execs: one that never does holds the lock
    # past its run's end.
    found = {_rel(path): where for path in _code() if (where := _forks(path.read_text()))}
    assert {path: where for path, where in found.items() if path not in FORKERS} == {}, (
        "a process is forked only to exec at once, as children.start's does"
    )
    assert set(FORKERS) <= set(found), "an exception that names nothing any more"


def test_pass_fds_and_set_inheritable_appear_only_where_handing_names() -> None:
    found: dict[str, list] = {}
    for path in _code():
        text = path.read_text()
        allowed = _in_start(text, HANDING[_rel(path)]) if _rel(path) in HANDING else set()
        if outside := [where for where in _hands_over(text) if where[0] not in allowed]:
            found[_rel(path)] = outside
    assert found == {}, "a descriptor is handed to a child on purpose only where HANDING names"
    # And there, it is: the scan sees each function's own; and one that takes pass_fds takes it by its name alone, so
    # that no caller hands a descriptor by its place among the arguments, unseen (review 256, 1).
    for name, functions in HANDING.items():
        text = (REPO / name).read_text()
        for function in functions:
            assert any(where[0] in _in_start(text, (function,)) for where in _hands_over(text)), (name, function)
        positional = [
            node.name
            for node in ast.parse(text).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and "pass_fds" in [arg.arg for arg in (*node.args.posonlyargs, *node.args.args)]
        ]
        assert positional == [], (name, positional)


def test_what_a_forked_child_runs_before_its_exec_is_two_calls_of_signal_s_and_nothing_else() -> None:
    # children._default_signals is every start's preexec_fn: Python runs it in a child forked beside the run's threads,
    # where a lock another thread held at the fork stays held for good, so it calls signal.signal and
    # signal.pthread_sigmask alone, which take none - no import, no log, no print, no file (review/code/C23.md 3).
    children_py = REPO / "lib" / "claude_vm" / "runs" / "children.py"
    tree = ast.parse(children_py.read_text())
    names = _names(tree)
    [function] = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == children._default_signals.__name__
    ]
    calls = {
        _dotted(node.func, names) or ast.unparse(node.func) for node in ast.walk(function) if isinstance(node, ast.Call)
    }
    assert calls == {"signal.signal", "signal.pthread_sigmask"}, calls
    assert not [
        node for node in ast.walk(function) if isinstance(node, (ast.Import, ast.ImportFrom, ast.With, ast.Global))
    ]
    # And it is what every start in the module hands Python to run there: no other function is run before an exec.
    given = [
        keyword.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == "preexec_fn"
    ]
    assert len(given) == 2 and all(isinstance(each, ast.Name) and each.id == function.name for each in given), given


def test_the_terminal_hold_s_ctrl_z_does_nothing_in_a_process_that_is_not_the_hold_s(monkeypatch) -> None:
    # A child the run forks while a live region holds the terminal is a copy with the hold's SIGTSTP handler still set
    # until its preexec_fn puts the default back: a Ctrl-Z that reaches it first must not stop it there, in a group of
    # its own after its setpgid, where no shell's fg goes on with it (_default_signals; review/code/C28.md 4).
    hold = live_region._Hold()
    hold.pid = os.getpid()
    taken: list[int] = []
    monkeypatch.setattr(live_region, "_at_default", taken.append)
    monkeypatch.setattr(os, "getpid", lambda: hold.pid + 1)
    hold._stopped(signal.SIGTSTP, None)
    monkeypatch.setattr(os, "getpid", lambda: hold.pid)
    assert taken == []
    # The control: in the hold's own process the Ctrl-Z is taken at its default.
    hold._stopped(signal.SIGTSTP, None)
    assert taken == [signal.SIGTSTP]


def test_every_module_of_runs_that_takes_a_lock_is_one_holders_reads() -> None:
    # A lock taken in a module whose locks the refusal never reads could be handed to a child. A flock is found as the
    # locks' own scan finds one, by any import of it (review/code/C6.md 6).
    taking = set()
    for path in repo_files("lib/claude_vm/runs", untracked=True):
        if path.suffix != ".py":
            continue
        rel = path.relative_to(REPO).as_posix()
        if "a flock" in _flocks_and_lock_folders(rel, path.read_text()):
            taking.add(".".join(path.relative_to(REPO / "lib").with_suffix("").parts))
    assert "claude_vm.runs.job" in taking
    assert {holder.__module__ for holder in children.HOLDERS} == taking


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("import subprocess\nsubprocess.Popen(['x'])", ["line 2: subprocess.Popen"]),
        ("import subprocess as sp\nsp.run(['x'])", ["line 2: subprocess.run"]),
        ("from subprocess import check_output\ncheck_output(['x'])", ["line 2: subprocess.check_output"]),
        ("import asyncio\nasyncio.create_subprocess_exec('x')", ["line 2: asyncio.create_subprocess_exec"]),
        (
            "from asyncio import subprocess as s\ns.create_subprocess_shell('x')",
            ["line 2: asyncio.subprocess.create_subprocess_shell"],
        ),
        ("loop.subprocess_exec(factory, 'x')", ["line 1: loop.subprocess_exec"]),
        ("import os\nos.system('x')", ["line 2: os.system"]),
        ("import os\nos.posix_spawn('x', ['x'], {})", ["line 2: os.posix_spawn"]),
        ("import os\nos.spawnv(os.P_WAIT, 'x', ['x'])", ["line 2: os.spawnv"]),
        ("import pty\npty.spawn('x')", ["line 2: pty.spawn"]),
        ("from multiprocessing import Process\nProcess(target=f)", ["line 2: multiprocessing.Process"]),
        (
            "import concurrent.futures\nconcurrent.futures.ProcessPoolExecutor()",
            ["line 2: concurrent.futures.ProcessPoolExecutor"],
        ),
        ("import posix\nposix.system('x')", ["line 2: posix.system"]),
        ("import posix\nposix.posix_spawn('x', ['x'], {})", ["line 2: posix.posix_spawn"]),
        ("import _posixsubprocess\n_posixsubprocess.fork_exec()", ["line 2: _posixsubprocess.fork_exec"]),
        ("import webbrowser\nwebbrowser.open(url)", ["line 2: webbrowser.open"]),
        ("import webbrowser\nwebbrowser.get().open(url)", ["line 2: webbrowser.get"]),
        ("import platform\nplatform.architecture()", ["line 2: platform.architecture"]),
        ("from platform import architecture\narchitecture(sys.executable)", ["line 2: platform.architecture"]),
        ("import platform\nplatform.processor()", ["line 2: platform.processor"]),
        ("import platform\nplatform.platform()", ["line 2: platform.platform"]),
        ("import platform\nplatform.machine()", []),
        ("import platform\nplatform.uname()", ["line 2: platform.uname"]),
        ("import ctypes.util\nctypes.util.find_library('c')", ["line 2: ctypes.util.find_library"]),
        ("from ctypes.util import find_library\nfind_library('c')", ["line 2: ctypes.util.find_library"]),
        ("import uuid\nuuid.getnode()", ["line 2: uuid.getnode"]),
        ("from uuid import uuid1\nuuid1()", ["line 2: uuid.uuid1"]),
        ("import uuid\nuuid.uuid4()", []),
        ("import pydoc\npydoc.pager(text)", ["line 2: pydoc.pager"]),
        ("import imaplib\nimaplib.IMAP4_stream('x')", ["line 2: imaplib.IMAP4_stream"]),
        ("import ensurepip\nensurepip.bootstrap()", ["line 2: ensurepip.bootstrap"]),
        ("import venv\nvenv.create(folder, with_pip=True)", ["line 2: venv.create"]),
        ("import platform\ngetattr(platform, 'architecture')()", ["line 2: an attribute of platform by its name"]),
        ("import ctypes.util\ngetattr(ctypes.util, name)('c')", ["line 2: an attribute of ctypes.util by its name"]),
        ("import imaplib\ngetattr(imaplib, 'IMAP4_stream')('x')", ["line 2: an attribute of imaplib by its name"]),
        ("import venv\ngetattr(venv, 'create')(folder, with_pip=True)", ["line 2: an attribute of venv by its name"]),
        ("import importlib\nimportlib.import_module('pydoc').pager(text)", ["line 2: pydoc imported by its name"]),
        ("__import__('ensurepip').bootstrap()", ["line 1: ensurepip imported by its name"]),
        ("import importlib\nimportlib.import_module('uuid').getnode()", ["line 2: uuid imported by its name"]),
        (
            "import importlib\nimportlib.import_module('subprocess').run(['x'])",
            ["line 2: subprocess imported by its name"],
        ),
        ("__import__('os').system('x')", ["line 1: os imported by its name"]),
        ("import os\ngetattr(os, 'system')('x')", ["line 2: an attribute of os by its name"]),
        # A constant's name, which starts nothing, is no start; a name the call is not given is one.
        ("import os\ngetattr(os, 'O_NOFOLLOW', 0)", []),
        ("import os\ngetattr(os, flag, 0)", ["line 2: an attribute of os by its name"]),
        ("import importlib\nimportlib.import_module(f'claude_vm.{module}')", []),
        ("import importlib\nimportlib.import_module('claude_vm.runs')", []),
        ("getattr(module, function)", []),
        ("import asyncio\nasyncio.run(main())", []),
        ("from claude_vm import platform\nplatform.system()", []),
        ("runs.run(draft, body)", []),
    ],
)
def test_the_scan_sees_each_way_to_start_a_child(source, found) -> None:
    assert _starts(source) == found


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("import os\nos.fork()", ["line 2: os.fork"]),
        ("from os import forkpty\nforkpty()", ["line 2: os.forkpty"]),
        ("import pty\npty.fork()", ["line 2: pty.fork"]),
        ("import multiprocessing\nmultiprocessing.set_start_method('fork')", ["line 2: a fork start method"]),
        ("import multiprocessing as mp\nmp.get_context(method='fork')", ["line 2: a fork start method"]),
        ("import posix\nposix.fork()", ["line 2: posix.fork"]),
        ("import posix\nposix.forkpty()", ["line 2: posix.forkpty"]),
        ("from multiprocessing import get_context as g\ng('fork')", ["line 2: a fork start method"]),
        ("import multiprocessing\nmultiprocessing.get_context(method)", ["line 2: a start method from a name"]),
        ("import multiprocessing\nmultiprocessing.get_context('spawn')", []),
        ("import os\nos.register_at_fork(after_in_child=f)", []),
    ],
)
def test_the_scan_sees_each_fork_with_no_exec(source, found) -> None:
    assert _forks(source) == found


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("subprocess.Popen(['x'], close_fds=False)", ["line 1: close_fds=False"]),
        ("subprocess.Popen(['x'], close_fds=0)", ["line 1: close_fds=0"]),
        ("subprocess.Popen(['x'], close_fds=flag)", ["line 1: close_fds=flag"]),
        ("subprocess.Popen(['x'], close_fds=not True)", ["line 1: close_fds=not True"]),
        ("subprocess.Popen(['x'], **{'close_fds': False})", ["line 1: close_fds in a mapping"]),
        ("subprocess.Popen(['x'], close_fds=True)", []),
    ],
)
def test_the_scan_sees_close_fds_turned_off(source, found) -> None:
    assert _closes_no_fds(source) == found


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("subprocess.Popen(['x'], pass_fds=(3,))", [(1, "pass_fds=")]),
        ("def f(pass_fds=()):\n    pass", [(1, "a parameter pass_fds")]),
        ("given = dict(pass_fds=fds)", [(1, "pass_fds=")]),
        ("handed = self.pass_fds", [(1, ".pass_fds")]),
        ("os.set_inheritable(fd, True)", [(1, "set_inheritable")]),
        ("os.set_inheritable(fd, flag)", [(1, "set_inheritable")]),
        ("sock.set_inheritable(True)", [(1, "set_inheritable")]),
        ("subprocess.Popen(['x'], **{'pass_fds': (3,)})", [(1, "'pass_fds'")]),
        ("os.dup2(lock, 9)", [(1, "dup2")]),
        ("os.dup2(lock, 9, inheritable=True)", [(1, "dup2")]),
        ("os.dup2(null, fd, inheritable=os.get_inheritable(lock))", [(1, "dup2")]),
        ("fcntl.fcntl(fd, fcntl.F_SETFD, 0)", [(1, "F_SETFD")]),
        ("fcntl.fcntl(fd, fcntl.F_DUPFD, 10)", [(1, "F_DUPFD")]),
        ("os.pipe2(0)", [(1, "pipe2")]),
        ("os.dup2(lock, 9, inheritable=False)", []),
        ("os.dup2(null, fd, inheritable=os.get_inheritable(fd))", []),
        ("fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 10)", []),
        ("os.set_inheritable(fd, False)", []),
    ],
)
def test_the_scan_sees_each_descriptor_handed_over(source, found) -> None:
    assert _hands_over(source) == found
