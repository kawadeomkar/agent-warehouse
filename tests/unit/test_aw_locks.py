"""The kernel's file locks a run holds: the fleet's, each machine's by its host and its name, and the short sections it
waits for (lib/claude_vm/runs/locks.py, and runs/__init__.py's run, which takes them; docs/architecture/engine/8-runs.md
§16.8).

Each run here is a child process of the test's, made by runs.run as a verb makes one, with the state folder in the
test's own home: two runs on two machines go side by side; a second on one machine is refused at once, naming the
first's job, its command, its start and the line that cancels it as the printer writes it, and leaves no job; a run that
makes alpha and one that configures it take one lock; a VM, an adopted machine and one name on two hosts take
different locks, and Alpha and alpha one; a run that names no machine and the runs that name one refuse each other;
two runs over the same two machines in opposite orders never both refuse; the sections wait, a build for the clones and
the clones for it, two creates one after the other, a wait ends at the run's stop and is cleared on its way out, a
section's clear clears its own wait alone, and a section is let go when its block raises; a holder killed with SIGKILL
holds nothing and nothing is cleared; twenty runs at once on one machine let exactly one through; run_lock: fleet
refuses any second run; exclusive and the runs refuse each other, and nothing is left held after its block. A refusal
never fails on what it reads, a holder's start no clock can say among it, and names no exclusive's command, which its
record may hold after it. A signal between the job and the ladder's handlers ends the run as the ladder says, and what
a refused run's drop left is said.

What differs within one process, as macOS's NFS takes a flock (X40a): a lock this process holds is never opened again,
by a probe, a read of its record or a second take, which is refused; two tasks of one run in one section exclusively go
one after the other, and two shared go side by side in one hold by one descriptor, a build waiting for both and a clone
for the build, even while the build still waits for another run, so two clones of one run in create's own clone follow
side by side while another run finds nextid free (review 228's finding 2); and the short writes take a short lock of
their own, a lock file in the locks folder named from the target's real path, never a folder's flock (the flock
scan), and two writers under one keep both changes, in two processes and in two threads.

The rules with a test of their own: no child of a run holds a lock (the child of a killed run, and C2's refusal of each
lock's descriptor); no module of runs/ keeps a pid or reads a process to decide a lock; only this module and job.py
take a flock, by any import of it, or a POSIX lock, and only this module names the locks' folder, by paths' names or
the literal; this module removes no file; a machine's lock is named from its host and name alone; nothing asks F_GETLK;
the holder's record is never truncated, in any spelling; take of twenty machines beside 400 lock files and 400 ended
jobs stays under a tenth of a second; and no module but cli/before.py and schema/words.py names RUN_LOCK or ATTENDED in
code.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import datetime
import errno
import fcntl
import hashlib
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import harness
import pytest
from aw_kit import environment
from harness import ENGINE_TOKEN, ENGINE_USER, REPO, repo_files
from test_aw_hostkeys import IDENTITY, ONE
from test_aw_job import _reads_a_process
from test_aw_packages import NEW
from test_aw_whole import _descriptors_of
from test_processes import _until

from claude_vm import runs
from claude_vm.engine import aliases, create, fleet
from claude_vm.fleet import hosts as fleet_hosts
from claude_vm.fleet import overrides, paths, record, sealed
from claude_vm.hosts import model as hosts
from claude_vm.pve import record as block
from claude_vm.pve.client import Denied
from claude_vm.runs import children, computer, lock_sets, locks
from claude_vm.runs import job as jobs
from claude_vm.schema import patterns, printer
from claude_vm.ssh import hostkeys
from claude_vm.vendors.transport import Unknown

LIB = REPO / "lib"
LOCKS_PY = LIB / "claude_vm" / "runs" / "locks.py"
DEVNULL = subprocess.DEVNULL

# A run in a child process, as a verb makes one through runs.run, from a spec in JSON: the test's folder and the run's
# tag there, the jobs folder, the verb and its values (from which runs.run works out the kind of its locks), the
# command, the machines and the policy of its locks. Its body says what it
# took and goes through its steps: a section (shared or not, with a counter of the next number inside it, held until the
# test's word), a child of its own in a session of its own, or a hold until the test's word. Each thing it says is one
# line of JSON in <tag>.out; a refusal says its sentence, the lock and the holder's job, and exits 1.
RUN = r"""
import asyncio, json, os, signal, sys, time
lib, spec = sys.argv[1], json.loads(sys.argv[2])
sys.path.insert(0, lib)
from pathlib import Path
from claude_vm import runs
from claude_vm.runs import attached, children, locks, rundir
from claude_vm.runs import job as jobs

folder, tag = Path(spec["folder"]), spec["tag"]


def say(**said):
    with open(folder / f"{tag}.out", "a") as out:
        out.write(json.dumps(said) + "\n")


async def word(name):
    # The test's word to go on: a file of the run's own in the test's folder.
    while not (folder / f"{tag}.{name}").exists():
        await asyncio.sleep(0.01)


async def body(ctx):
    say(taken=ctx.job.id, locks=ctx.job.read().get("locks"))
    if spec.get("stopped"):
        await asyncio.wait_for(ctx.cancelled.wait(), 60)
        say(stopped=True)
        return 0
    for at, step in enumerate(spec.get("steps", [])):
        if "section" in step:
            async with locks.section(ctx, step["section"], shared=step.get("shared", False)):
                said = {}
                if step.get("counter"):
                    counter = folder / "counter"
                    number = int(counter.read_text()) if counter.exists() else 100
                    await asyncio.sleep(0.3)
                    counter.write_text(str(number + 1))
                    said["next"] = number
                say(entered=step["section"], at=at, **said)
                if step.get("hold"):
                    await word(f"go{at}")
            say(left=step["section"], at=at)
        elif step.get("child"):
            argv = [sys.executable, "-I", "-c", "import time; time.sleep(300)"]
            null = asyncio.subprocess.DEVNULL
            process = await children.start(
                ctx.job, argv, children.SESSION, dict(os.environ), null, null, null, children.PROGRAM
            )
            say(child=process.pid)
        else:
            say(holding=at)
            await word(f"go{at}")
    return 0


def after(module, name, then):
    real = getattr(module, name)

    def wrapped(*args, **kwargs):
        result = real(*args, **kwargs)
        then(result, *args)
        return result

    setattr(module, name, wrapped)


def before(module, name, first):
    real = getattr(module, name)

    def wrapped(*args, **kwargs):
        first(*args)
        return real(*args, **kwargs)

    setattr(module, name, wrapped)


signum = getattr(signal, spec.get("signal", "SIGINT"))
if spec.get("signal_at") == "made":
    after(jobs, "create", lambda *_: os.kill(os.getpid(), signum))
elif spec.get("signal_at") == "taken":
    after(locks, "take", lambda *_: os.kill(os.getpid(), signum))
elif spec.get("signal_at") == "ladder":
    terminal = attached._terminal

    def signalled_then_terminal():
        os.kill(os.getpid(), signum)
        return terminal()

    attached._terminal = signalled_then_terminal
after(jobs, "drop", lambda left, job: say(dropped=job.id, left=left))
if spec.get("pause_after_write"):
    # A pause after each lock held exclusively and its record written, so that two runs started together interleave.
    after(locks, "_write", lambda *_: time.sleep(spec["pause_after_write"]))
if spec.get("pause_before_let_go"):
    # A pause before a run lets go of what it took, so that a run refused part way holds its first lock a while too.
    before(locks, "_let_go", lambda *_: time.sleep(spec["pause_before_let_go"]))
if spec.get("stuck") == "refused":
    # The job's folder read-only once its directory is made: the drop of a refused run cannot unlink its record.
    after(rundir, "make", lambda made, job: os.chmod(job.folder, 0o500))
elif spec.get("stuck") == "make":
    def failing(job):
        os.chmod(job.folder, 0o500)
        raise OSError(28, "No space left on device")

    rundir.make = failing
if spec.get("vanish"):
    # The holder's record gone between its state and its read, as a drop beside the refusal leaves it.
    jobs.Job.read = lambda self: {}
if spec.get("start_at"):
    say(ready=True)
    while not os.path.exists(spec["start_at"]):
        time.sleep(0.005)

draft = runs.Draft(
    Path(spec["jobs"]),
    spec.get("verb", "deploy"),
    spec["command"],
    "pve",
    [],
    {"kind": "terminal"},
    True,
    values=spec.get("values", {}),
    lock_machines=[tuple(pair) for pair in spec.get("machines", [])],
    lock_policy=spec.get("policy", "machine"),
)
try:
    status = runs.run(draft, body)
except locks.Held as held:
    say(refused=held.sentence, lock=held.lock, job=held.job)
    sys.exit(1)
except OSError as error:
    say(error=str(error), notes=getattr(error, "__notes__", []))
    sys.exit(2)
say(ended=status)
sys.exit(status)
"""

# A lock held by hand, as no run of the engine's holds one: its file opened, taken exclusively, and the record given
# written at offset 0, until the test closes standard input.
HOLD = r"""
import fcntl, os, sys
path, record = sys.argv[1], sys.argv[2].encode()
held = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(held, fcntl.LOCK_EX)
os.pwrite(held, record, 0)
print("held", flush=True)
sys.stdin.read()
"""

# take timed in a child process: its job made, then twenty of the machines whose lock files the test made taken.
TIMED = r"""
import json, sys, time
lib, jobs_dir, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, lib)
from pathlib import Path
from claude_vm.runs import locks
from claude_vm.runs import job as jobs

made = jobs.create(Path(jobs_dir), "deploy", "aw deploy", "pve", [], {"kind": "terminal"}, True)
machines = [("pve", f"m{at:03d}") for at in range(0, 400, 400 // count)]
began = time.perf_counter()
taken = locks.take(made, "machines", machines, "machine")
print(json.dumps({"seconds": time.perf_counter() - began, "taken": len(taken)}), flush=True)
"""

# A lock tried without waiting by a process of the test's that is no run: whether it is free, let go at once.
TRY = r"""
import fcntl, os, sys
held = os.open(sys.argv[1], os.O_RDWR)
try:
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    print("held")
else:
    print("free")
"""

STARTING_OR_ENDING = "error: alpha on pve is held by a run that is starting or ending: try again"
# The holder's job could not be read: its lock's probe met an error, which is said, never a free lock.
UNREAD = "error: alpha on pve is held, and the run that holds it could not be read ({why}): try again"
# The fleet's lock held exclusively with no running job named: an exclusive's write, or a holder that writes no record.
FLEET_HELD = "error: the fleet is held for one write, or by a run that is starting or ending: try again"
# A verb and its values that come to each kind of lock, as runs.run works it out (runs/lock_sets.py).
KIND_WORDS = {"machines": ("deploy", {}), "fleet": ("init", {}), "none": ("deploy", {"check": True})}
NEXTID = lock_sets.section_name(lock_sets.NEXTID, "pve")
TEMPLATE = lock_sets.section_name(lock_sets.TEMPLATE, "pve")


@pytest.fixture
def state(home: Path) -> Path:
    """The state folder of the test's own fleet home, as fleet/paths.py names it."""
    return paths.state(paths.home(REPO))


class Run:
    """A run started in a child process, and what it said."""

    def __init__(self, process: subprocess.Popen, folder: Path, tag: str) -> None:
        self.process, self.folder, self.tag = process, folder, tag

    def said(self) -> list[dict]:
        out = self.folder / f"{self.tag}.out"
        text = out.read_text() if out.is_file() else ""
        return [json.loads(line) for line in text.split("\n")[:-1]]

    def first(self, *keys: str, timeout: float = 60) -> dict:
        """The first thing it said that holds one of keys, waited for."""
        deadline = time.monotonic() + timeout
        while True:
            found = next((said for said in self.said() if any(key in said for key in keys)), None)
            if found is not None:
                return found
            if self.process.poll() is not None or time.monotonic() > deadline:
                err = (self.folder / f"{self.tag}.err").read_text()
                pytest.fail(f"{self.tag} said none of {keys}: {self.said()}\n{err}")
            time.sleep(0.02)

    def entered(self) -> bool:
        return any("entered" in said for said in self.said())

    def go(self, at: int) -> None:
        (self.folder / f"{self.tag}.go{at}").touch()

    def wait(self, timeout: float = 60) -> int:
        return self.process.wait(timeout=timeout)

    @property
    def err(self) -> str:
        return (self.folder / f"{self.tag}.err").read_text()


@contextlib.contextmanager
def runs_started(home: Path, state: Path, tmp_path: Path) -> Iterator[Callable[..., Run]]:
    """What starts a run in a child process: starting(tag, kind=..., machines=[(host, name)], command=..., **spec), the
    kind given as a verb and values that come to it (KIND_WORDS), or as verb= and values= in spec. Every run still
    going at the end is ended whole, and every child one said it started. The start fixture's, and
    test_aw_lock_sets.py's."""
    started: list[Run] = []
    temporary = tmp_path / "tmp"
    temporary.mkdir()

    def starting(
        tag: str, kind: str = "machines", machines: tuple | list = (), command: str = "aw deploy alpha", **spec: object
    ) -> Run:
        verb, values = KIND_WORDS[kind]
        given = {
            "folder": str(tmp_path),
            "tag": tag,
            "jobs": str(state / paths.JOBS),
            "verb": verb,
            "values": values,
            "machines": [list(pair) for pair in machines],
            "command": command,
            **spec,
        }
        with open(tmp_path / f"{tag}.err", "wb") as err:
            process = subprocess.Popen(
                [sys.executable, "-I", "-c", RUN, str(LIB), json.dumps(given)],
                stdin=DEVNULL,
                stdout=DEVNULL,
                stderr=err,
                env=environment(home, {"TMPDIR": str(temporary)}),
                preexec_fn=harness._default_signals,  # only signal, safe beside xdist's thread
            )
        run = Run(process, tmp_path, tag)
        started.append(run)
        return run

    try:
        yield starting
    finally:
        for run in started:
            if run.process.poll() is None:
                harness._end(run.process)
        for run in started:
            for said in run.said():
                if "child" in said:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.kill(said["child"], signal.SIGKILL)


@pytest.fixture
def start(home: Path, state: Path, tmp_path: Path) -> Iterator[Callable[..., Run]]:
    """Starts a run in a child process (runs_started)."""
    with runs_started(home, state, tmp_path) as starting:
        yield starting


@pytest.fixture
def own_job(state: Path) -> Iterator[jobs.Job]:
    """A job made in the test's own process, for what a run's process alone can ask; its locks closed and the job
    dropped at the end."""
    made = jobs.create(state / paths.JOBS, "deploy", "aw deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    try:
        yield made
    finally:
        locks._let_go(jobs._key(made.folder))
        if made._held_here() is not None:
            jobs.drop(made)


@contextlib.contextmanager
def _held_by_hand(home: Path, path: Path, record: bytes) -> Iterator[None]:
    """path's lock held exclusively by a process of the test's that is no run, with record as its first line."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", HOLD, str(path), record.decode()],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=environment(home),
    )
    try:
        assert process.stdout is not None and process.stdout.readline().strip() == "held"
        yield
    finally:
        if process.stdin is not None:
            process.stdin.close()
        process.wait(timeout=30)
        if process.stdout is not None:
            process.stdout.close()


def _record(state: Path, job_id: str) -> dict:
    found = jobs.find(state / paths.JOBS, job_id)
    return found.read() if found is not None else {}


def _waiting_for(state: Path, job_id: str) -> str | None:
    """The section a run's record says it waits for, if any."""
    waiting = _record(state, job_id).get("waiting") or {}
    return waiting.get("section")


def _started(started: float) -> str:
    """A start as a refusal says it, worked out here on its own: UTC, as ps says it, its spaces collapsed."""
    moment = datetime.datetime.fromtimestamp(started, datetime.timezone.utc)
    return f"{moment:%a %b} {moment.day} {moment:%H:%M:%S %Y} UTC"


def _ended(pid: int) -> bool:
    found = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return not found or found.startswith("Z")


def _files_open(pid: int) -> list[str]:
    """The files a process has open, by their real paths: /proc's on Linux, lsof's elsewhere."""
    fds = Path(f"/proc/{pid}/fd")
    if fds.is_dir():
        found = []
        for descriptor in fds.iterdir():
            with contextlib.suppress(OSError):
                found.append(os.readlink(descriptor))
        return found
    listed = subprocess.run(["lsof", "-a", "-p", str(pid), "-F", "n"], capture_output=True, text=True).stdout
    return [os.path.realpath(line[1:]) for line in listed.splitlines() if line.startswith("n/")]


def _named(holder: str, command: str, state: Path) -> str:
    """The sentence a lock refused says of a holder that runs, as the module and the printer write it."""
    record = _record(state, holder)
    cancel = printer.line("cancel", {"job": holder}, refused=False)
    return f"held by job {holder}, `{command}`, started {_started(record['started'])}: `{cancel}` stops it"


# ---------------------------------------------------------------- side by side, or refused ----


def test_two_runs_on_two_machines_go_side_by_side_each_holding_its_own(start, state) -> None:
    alpha = start("alpha", machines=[("pve", "alpha")], steps=[{}])
    beta = start("beta", machines=[("pve", "beta")], command="aw deploy beta", steps=[{}])
    assert alpha.first("taken")["locks"] == ["fleet:shared", "machine-pve@alpha:exclusive"]
    assert beta.first("taken")["locks"] == ["fleet:shared", "machine-pve@beta:exclusive"]
    # Both under way at once, each holding what it took until it ends.
    alpha.first("holding")
    beta.first("holding")
    for run in (alpha, beta):
        record = _record(state, run.first("taken")["taken"])
        assert record["locks"] == run.first("taken")["locks"]
        run.go(0)
    assert alpha.wait() == 0 and beta.wait() == 0
    # Each lock file is the state folder's, at 0600 in a folder at 0700.
    folder = state / paths.LOCKS
    assert oct(folder.stat().st_mode & 0o777) == oct(paths.DIR_MODE)
    runs = sorted(path.name for path in folder.iterdir() if not path.name.startswith(locks.SHORT))
    assert runs == ["fleet", "machine-pve@alpha", "machine-pve@beta"]
    assert {oct(path.stat().st_mode & 0o777) for path in folder.iterdir()} == {oct(paths.FILE_MODE)}


def test_a_second_run_on_one_machine_is_refused_at_once_naming_the_first_and_leaves_no_job(start, state) -> None:
    first = start("first", machines=[("pve", "alpha")], steps=[{}])
    holder = first.first("taken")["taken"]
    second = start("second", machines=[("pve", "alpha")], command="aw deploy --only=configure alpha")
    refused = second.first("refused")
    assert second.wait() == 1
    assert refused["refused"] == f"error: alpha on pve is {_named(holder, 'aw deploy alpha', state)}"
    assert refused["lock"] == "machine-pve@alpha" and refused["job"] == holder
    # It dropped its job once, and none is left of it.
    assert len([said for said in second.said() if "dropped" in said]) == 1
    assert [job.id for job in jobs.listed(state / paths.JOBS)] == [holder]
    assert "Traceback" not in second.err
    first.go(0)
    assert first.wait() == 0


def test_a_run_that_makes_a_machine_and_one_that_configures_it_take_one_lock(start, state) -> None:
    # The first is inside the next VM ID's section: the VM does not exist yet, and its lock is its host's and name's.
    making = start("making", machines=[("pve", "alpha")], steps=[{"section": NEXTID, "hold": True}])
    making.first("entered")
    holder = making.first("taken")["taken"]
    configuring = start("configuring", machines=[("pve", "alpha")], command="aw deploy --only=configure alpha")
    refused = configuring.first("refused")
    assert refused["lock"] == locks.machine_lock("pve", "alpha") == "machine-pve@alpha"
    assert refused["job"] == holder
    making.go(0)
    assert making.wait() == 0


def test_a_vm_an_adopted_machine_and_one_name_on_two_hosts_take_different_locks(start, state) -> None:
    given = {"vm": ("pve", "alpha"), "adopted": ("machines", "pi"), "elsewhere": ("nuc", "alpha")}
    started = {
        tag: start(tag, machines=[pair], command=f"aw deploy {pair[1]}", steps=[{}]) for tag, pair in given.items()
    }
    held = {tag: run.first("taken")["locks"] for tag, run in started.items()}
    assert held == {
        "vm": ["fleet:shared", "machine-pve@alpha:exclusive"],
        "adopted": ["fleet:shared", "machine-machines@pi:exclusive"],
        "elsewhere": ["fleet:shared", "machine-nuc@alpha:exclusive"],
    }
    again = start("again", machines=[("machines", "pi")], command="aw deploy pi")
    holder = started["adopted"].first("taken")["taken"]
    assert (
        again.first("refused")["refused"] == f"error: the adopted machine pi is {_named(holder, 'aw deploy pi', state)}"
    )
    for run in started.values():
        run.go(0)
        assert run.wait() == 0


def test_the_adopted_host_s_word_is_no_host_s_and_neither_name_holds_an_at() -> None:
    assert locks.ADOPTED in hosts.RESERVED
    for pattern in ("current_host", "host_name", "vm_name"):
        assert not patterns.full(pattern, "a@b")
    assert locks.machine_lock("pve", "alpha") == "machine-pve@alpha"
    assert locks.machine_lock("machines", "pi") == "machine-machines@pi"
    assert locks.machine_lock("nuc", "2nd-vm.lab") == "machine-nuc@2nd-vm.lab"


@pytest.mark.parametrize(
    ("host", "name"),
    [
        ("pve", "a@b"),
        ("p@ve", "alpha"),
        ("pve", "alpha,beta"),
        ("pve", "-alpha"),
        ("pve", "../alpha"),
        ("PVE", "a"),
        ("pve", ""),
        ("", "alpha"),
        ("pve", "alpha\n"),
    ],
)
def test_a_machine_s_lock_takes_one_host_and_one_name(host, name) -> None:
    with pytest.raises(ValueError):
        locks.machine_lock(host, name)


def test_a_machine_s_name_is_one_lock_in_either_case(start, state) -> None:
    # Folded to lower case, so that Alpha and alpha are one lock on every disk, as on macOS's: it only refuses more
    # (C6.md 7).
    assert locks.machine_lock("pve", "Alpha") == locks.machine_lock("pve", "alpha") == "machine-pve@alpha"
    first = start("first", machines=[("pve", "alpha")], steps=[{}])
    holder = first.first("taken")["taken"]
    again = start("again", machines=[("pve", "Alpha")], command="aw deploy Alpha")
    assert again.first("refused")["refused"] == f"error: alpha on pve is {_named(holder, 'aw deploy alpha', state)}"
    assert again.wait() == 1
    first.go(0)
    assert first.wait() == 0
    made = sorted(path.name for path in (state / paths.LOCKS).iterdir() if not path.name.startswith(locks.SHORT))
    assert made == ["fleet", "machine-pve@alpha"]


def test_a_machine_named_twice_is_one_lock_taken_once(own_job, state) -> None:
    # A run never refuses itself, its own first descriptor refusing its second (C6.md 3).
    taken = locks.take(own_job, "machines", [("pve", "alpha"), ("pve", "Alpha"), ("pve", "alpha")], "machine")
    assert taken == ["fleet:shared", "machine-pve@alpha:exclusive"]


def test_a_run_naming_no_machine_is_refused_while_either_runs_and_refuses_both_while_it_runs(start, state) -> None:
    alpha = start("alpha", machines=[("pve", "alpha")], steps=[{}])
    beta = start("beta", machines=[("pve", "beta")], command="aw deploy beta", steps=[{}])
    alpha.first("taken")
    beta.first("taken")
    listing = printer.line("logs", {}, refused=False)
    under_way = (
        "error: runs on machines of this fleet are under way, and this run needs the whole fleet:"
        f" `{listing}` lists them"
    )
    for at, still in enumerate((alpha, beta)):
        # A run of the whole fleet (no names), and a run whose kind is the fleet's (init), each refused.
        for kind in ("machines", "fleet"):
            whole = start(f"whole-{kind}-{at}", kind=kind, command="aw deploy")
            refused = whole.first("refused")
            assert (refused["refused"], refused["lock"], refused["job"]) == (under_way, "fleet", None)
            assert whole.wait() == 1
        still.go(0)
        assert still.wait() == 0
    whole = start("whole", command="aw deploy", steps=[{}])
    taken = whole.first("taken")
    assert taken["locks"] == ["fleet:exclusive"]
    for name in ("alpha", "beta"):
        refused = start(f"{name}-again", machines=[("pve", name)], command=f"aw deploy {name}").first("refused")
        assert refused["refused"] == f"error: the fleet is {_named(taken['taken'], 'aw deploy', state)}"
        assert refused["lock"] == "fleet"
    whole.go(0)
    assert whole.wait() == 0


# ---------------------------------------------------------------- the sections ----


def test_clones_share_the_template_s_section_and_a_build_waits_for_them_and_they_for_it(start, state) -> None:
    clone = {"section": TEMPLATE, "shared": True, "hold": True}
    first = start("first", machines=[("pve", "a")], steps=[clone])
    second = start("second", machines=[("pve", "b")], steps=[clone])
    first.first("entered")
    second.first("entered")
    build = start("build", machines=[("pve", "c")], steps=[{"section": TEMPLATE, "hold": True}])
    built = build.first("taken")["taken"]
    _until(lambda: _waiting_for(state, built) == TEMPLATE, "the build waiting for the clones")
    assert _record(state, built)["waiting"]["text"] == "waiting for another run to leave the section template-pve"
    first.go(0)
    assert first.wait() == 0
    time.sleep(0.3)
    assert not build.entered()
    second.go(0)
    build.first("entered")
    assert _record(state, built)["waiting"] is None
    # A clone that comes while the template is built waits for the build.
    later = start("later", machines=[("pve", "d")], steps=[clone])
    waits = later.first("taken")["taken"]
    _until(lambda: _waiting_for(state, waits) == TEMPLATE, "the clone waiting for the build")
    assert not later.entered()
    build.go(0)
    later.first("entered")
    later.go(0)
    assert [run.wait() for run in (second, build, later)] == [0, 0, 0]


def test_two_creates_take_the_next_vm_id_one_after_the_other(start, state, tmp_path) -> None:
    # One holds the section with its number taken: the other waits, says so, and takes the next.
    held = start("held", machines=[("pve", "x1")], steps=[{"section": NEXTID, "counter": True, "hold": True}])
    assert held.first("entered")["next"] == 100
    waits = start("waits", machines=[("pve", "x2")], steps=[{"section": NEXTID, "counter": True}])
    waiting = waits.first("taken")["taken"]
    _until(lambda: _waiting_for(state, waiting) == NEXTID, "the second create waiting")
    held.go(0)
    assert waits.first("entered")["next"] == 101
    assert held.wait() == 0 and waits.wait() == 0
    # Two started at once: each reads the next number and writes it back, inside the section, never both at once.
    go = tmp_path / "start"
    together = [
        start(tag, machines=[("pve", tag)], start_at=str(go), steps=[{"section": NEXTID, "counter": True}])
        for tag in ("y1", "y2")
    ]
    for run in together:
        run.first("ready")
    go.touch()
    assert sorted(run.first("entered")["next"] for run in together) == [102, 103]
    assert [run.wait() for run in together] == [0, 0]


def test_a_wait_for_a_section_ends_once_the_run_is_stopped(start, state) -> None:
    holder = start("holder", machines=[("pve", "x1")], steps=[{"section": NEXTID, "hold": True}])
    holder.first("entered")
    waiter = start("waiter", machines=[("pve", "x2")], steps=[{"section": NEXTID}])
    waiting = waiter.first("taken")["taken"]
    _until(lambda: _waiting_for(state, waiting) == NEXTID, "the run waiting for the section")
    # Sent while it waits on something held and nothing forks.
    os.kill(waiter.process.pid, signal.SIGINT)
    # Well inside the stop's grace: the wait ended at the stop, and the section was never entered.
    assert waiter.wait(timeout=20) == 130
    record = _record(state, waiting)
    assert (record["outcome"], record["why"], record["waiting"]) == ("cancelled", "Ctrl-C", None)
    assert not waiter.entered()
    holder.go(0)
    assert holder.wait() == 0


async def _until_waiting(state: Path, job_id: str, section: str) -> None:
    while _waiting_for(state, job_id) != section:
        await asyncio.sleep(0.01)


def test_a_section_s_clear_clears_its_own_wait_alone(own_job, home, state) -> None:
    # A run keeps one wait in its record: one machine leaving a section never clears another machine's wait, a
    # sign-in's among them, which an agent reads to know that a person is wanted (C6.md 8).
    ctx = SimpleNamespace(job=own_job, emit=own_job.emit, cancelled=asyncio.Event())
    sign_in = "Approve the sign-in in your browser"
    with contextlib.ExitStack() as holding:
        holding.enter_context(_held_by_hand(home, state / paths.LOCKS / TEMPLATE, b"{}\n"))

        async def enter() -> None:
            async with locks.section(ctx, TEMPLATE, machine="a"):  # type: ignore[arg-type]
                pass

        async def scenario() -> None:
            entering = asyncio.ensure_future(enter())
            await asyncio.wait_for(_until_waiting(state, own_job.id, TEMPLATE), 30)
            assert own_job.read()["waiting"]["machine"] == "a"
            own_job.emit("waiting", "b", sign_in)
            holding.close()
            await asyncio.wait_for(entering, 30)

        asyncio.run(scenario())
    assert {name: own_job.read()["waiting"][name] for name in ("machine", "text")} == {"machine": "b", "text": sign_in}
    # In the record: a clear that names a section clears only that section's wait of its machine; one that names none
    # clears whatever waits.
    own_job.emit("waiting", "a", "waiting for another run to leave the section template-pve", section=TEMPLATE)
    for machine, section in (("b", TEMPLATE), ("a", NEXTID), (None, TEMPLATE)):
        own_job.emit("waiting", machine, "", section=section)
        assert own_job.read()["waiting"]["machine"] == "a", (machine, section)
    own_job.emit("waiting", "a", "", section=TEMPLATE)
    assert own_job.read()["waiting"] is None
    own_job.emit("waiting", "b", sign_in)
    own_job.emit("waiting", None, "")
    assert own_job.read()["waiting"] is None


def test_a_section_s_wait_the_run_s_stop_ended_is_cleared_before_the_stop_leaves_it(own_job, home, state) -> None:
    # A wait ended by the run's stop is cleared on its way out, never left in the record through the stop's grace, on a
    # job that reads cancelling while another machine of the run goes on (C7.md 6).
    ctx = SimpleNamespace(job=own_job, emit=own_job.emit, cancelled=asyncio.Event())
    heard: list[jobs.Event] = []
    own_job.listen(heard.append)
    with _held_by_hand(home, state / paths.LOCKS / TEMPLATE, b"{}\n"):

        async def enter() -> None:
            async with locks.section(ctx, TEMPLATE, machine="a"):  # type: ignore[arg-type]
                pytest.fail("the section was entered while another held it")

        async def scenario() -> None:
            entering = asyncio.ensure_future(enter())
            await asyncio.wait_for(_until_waiting(state, own_job.id, TEMPLATE), 30)
            ctx.cancelled.set()
            with pytest.raises(asyncio.CancelledError):
                await entering
            # Cleared by the time the stop leaves the section, the run's own end not yet come.
            assert own_job.read()["waiting"] is None

        asyncio.run(scenario())
    waits = [(event.machine, event.text, event.data) for event in heard if event.kind == "waiting"]
    assert waits[-1] == ("a", "", {"section": TEMPLATE}) and len(waits) == 2, waits


def test_a_section_is_let_go_when_its_block_raises(own_job, home, state) -> None:
    # One machine's failed clone, caught by a run that goes on with its others, must not keep the template's section
    # from every other run until the run ends (C6.md 3).
    ctx = SimpleNamespace(job=own_job, emit=own_job.emit, cancelled=asyncio.Event())
    before = dict(locks.locks_held())

    async def failing() -> None:
        async with locks.section(ctx, TEMPLATE):  # type: ignore[arg-type]
            raise RuntimeError("the clone failed")

    with pytest.raises(RuntimeError, match="the clone failed"):
        asyncio.run(failing())
    assert locks.locks_held() == before
    tried = subprocess.run(
        [sys.executable, "-I", "-c", TRY, str(state / paths.LOCKS / TEMPLATE)],
        capture_output=True,
        text=True,
        env=environment(home),
        timeout=30,
        check=True,
    )
    assert tried.stdout.strip() == "free"


# ---------------------------------------------------------------- a holder that dies, and many at once ----


def test_a_holder_killed_with_sigkill_holds_nothing_and_nothing_is_cleared(start, state) -> None:
    killed = start("killed", machines=[("pve", "alpha")], steps=[{"child": True}, {}])
    holder = killed.first("taken")["taken"]
    child = killed.first("child")["child"]
    killed.first("holding")
    lock = state / paths.LOCKS / "machine-pve@alpha"
    before = lock.stat()
    os.kill(killed.process.pid, signal.SIGKILL)
    assert killed.wait() == -signal.SIGKILL
    # Its child outlives it, and holds no lock: no file of the locks' folder or of a job's folder is open in it.
    assert not _ended(child)
    kept = [
        name
        for name in _files_open(child)
        if name.startswith(os.path.realpath(state / paths.LOCKS))
        or name.startswith(os.path.realpath(state / paths.JOBS))
    ]
    assert kept == []
    after = start("after", machines=[("pve", "alpha")], steps=[{}])
    assert after.first("taken")["locks"] == ["fleet:shared", "machine-pve@alpha:exclusive"]
    # Nothing was cleared: the same file, and the killed run's job reads lost.
    assert (lock.stat().st_ino, lock.stat().st_dev) == (before.st_ino, before.st_dev)
    found = jobs.find(state / paths.JOBS, holder)
    assert found is not None and jobs.state(found) == "lost"
    after.go(0)
    assert after.wait() == 0


def test_twenty_runs_at_once_on_one_machine_let_exactly_one_through(start, state, tmp_path) -> None:
    go = tmp_path / "start"
    started = [start(f"r{at:02d}", machines=[("pve", "alpha")], start_at=str(go), steps=[{}]) for at in range(20)]
    for run in started:
        run.first("ready", timeout=120)
    go.touch()
    answers = {run.tag: run.first("taken", "refused") for run in started}
    through = [run for run in started if "taken" in answers[run.tag]]
    assert len(through) == 1, answers
    winner = answers[through[0].tag]["taken"]
    named = f"error: alpha on pve is {_named(winner, 'aw deploy alpha', state)}"
    for run in started:
        if run is through[0]:
            continue
        refused = answers[run.tag]
        assert refused["lock"] == "machine-pve@alpha"
        assert refused["refused"] in (named, STARTING_OR_ENDING), refused
        assert run.wait() == 1 and "Traceback" not in run.err
    assert [job.id for job in jobs.listed(state / paths.JOBS)] == [winner]
    through[0].go(0)
    assert through[0].wait() == 0


def test_two_runs_over_the_same_machines_in_opposite_orders_never_both_refuse(start, state, tmp_path) -> None:
    # Taken in the order of the files' names, whatever order they were given in, so that of two runs over overlapping
    # machines one always goes on (C6.md 2). A pause after each lock held lets the two interleave, and a pause before a
    # refused run lets go keeps its first lock held while the other tries it: taken in the order given, each takes its
    # first machine and both are refused at their second, every round (review/code/C7.md 3). The outcome, one through
    # and one refused, holds the order by itself; the taken run's list of locks holds it again, in the order taken.
    for at in range(5):
        go = tmp_path / f"start{at}"
        pair = [
            start(
                f"{tag}{at}",
                machines=given,
                start_at=str(go),
                pause_after_write=0.3,
                pause_before_let_go=0.3,
                steps=[{}],
                command=command,
            )
            for tag, given, command in (
                ("ab", [("pve", "a"), ("pve", "b")], "aw deploy a b"),
                ("ba", [("pve", "b"), ("pve", "a")], "aw deploy b a"),
            )
        ]
        for run in pair:
            run.first("ready")
        go.touch()
        answers = [run.first("taken", "refused") for run in pair]
        assert sorted("taken" in answer for answer in answers) == [False, True], answers
        for run, answer in zip(pair, answers, strict=True):
            if "taken" in answer:
                assert answer["locks"] == ["fleet:shared", "machine-pve@a:exclusive", "machine-pve@b:exclusive"]
                run.go(0)
        assert sorted(run.wait() for run in pair) == [0, 1]


# ---------------------------------------------------------------- the policies ----


def test_under_run_lock_fleet_any_second_run_is_refused(start, state) -> None:
    first = start("first", machines=[("pve", "alpha")], policy="fleet", steps=[{}])
    taken = first.first("taken")
    assert taken["locks"] == ["fleet:exclusive"]
    for tag, policy, name in (("beside", "machine", "beta"), ("also", "fleet", "gamma")):
        refused = start(tag, machines=[("pve", name)], policy=policy, command=f"aw deploy {name}").first("refused")
        assert refused["refused"] == f"error: the fleet is {_named(taken['taken'], 'aw deploy alpha', state)}"
    first.go(0)
    assert first.wait() == 0


def test_the_policy_is_run_lock_s_and_no_policy_takes_no_lock() -> None:
    # No word makes a run take no lock (the clean slate's decision 8): the policy is the setting run_lock's alone.
    assert locks.POLICIES == ("machine", "fleet")
    assert [locks.policy_of(run_lock) for run_lock in ("machine", "fleet")] == ["machine", "fleet"]
    for wrong in ("none", "machines", ""):
        with pytest.raises(ValueError):
            locks.policy_of(wrong)


def test_a_run_whose_kind_is_none_takes_no_lock_whatever_the_policy(start, state) -> None:
    whole = start("whole", command="aw deploy", steps=[{}])
    assert whole.first("taken")["locks"] == ["fleet:exclusive"]
    for policy in locks.POLICIES:
        machines = [("pve", "alpha")]
        dry = start(f"dry-{policy}", kind="none", machines=machines, policy=policy, command="aw deploy --check")
        said = dry.first("taken", "refused")
        assert said.get("locks") == [] and dry.wait() == 0, said
    whole.go(0)
    assert whole.wait() == 0


def test_a_draft_always_carries_its_verb_s_values() -> None:
    with pytest.raises(TypeError):
        runs.Draft(Path("jobs"), "deploy", "aw deploy", None, [], {"kind": "terminal"}, True)  # type: ignore[call-arg]
    draft = runs.Draft(Path("jobs"), "deploy", "aw deploy", None, [], {"kind": "terminal"}, True, values={})
    assert (draft.lock_machines, draft.lock_policy) == ((), "machine")
    assert not hasattr(draft, "lock_kind"), "the kind is the table's, worked out by runs.run: never a verb's own"


# ---------------------------------------------------------------- exclusive, and whether a run lives ----


def test_exclusive_and_the_runs_refuse_each_other_and_nothing_is_left_held_after_its_block(start, state) -> None:
    alpha = start("alpha", machines=[("pve", "alpha")], steps=[{}])
    alpha.first("taken")
    listing = printer.line("logs", {}, refused=False)
    with pytest.raises(locks.Held) as refused, locks.exclusive(state, "aw host nuc"):
        pytest.fail("the fleet taken for one write beside a run")
    assert refused.value.sentence == (
        f"error: runs on machines of this fleet are under way, and `aw host nuc` needs the whole fleet: `{listing}`"
        " lists them"
    )
    alpha.go(0)
    assert alpha.wait() == 0
    whole = start("whole", command="aw deploy", steps=[{}])
    taken = whole.first("taken")["taken"]
    with pytest.raises(locks.Held) as refused, locks.exclusive(state, "aw vault --rotate"):
        pytest.fail("the fleet taken for one write beside a run of the whole fleet")
    assert refused.value.sentence == f"error: the fleet is {_named(taken, 'aw deploy', state)}"
    whole.go(0)
    assert whole.wait() == 0
    before = dict(locks.locks_held())
    with locks.exclusive(state, "aw host nuc"):
        # Its command is the record, for a person who reads the file; a refusal never names it (C6.md 5).
        assert json.loads((state / paths.LOCKS / "fleet").read_bytes().split(b"\n")[0]) == {"command": "aw host nuc"}
        for tag, kind, machines in (("named", "machines", [("pve", "alpha")]), ("fleetwide", "fleet", [])):
            run = start(tag, kind=kind, machines=machines)
            said = run.first("refused")
            assert said["refused"] == FLEET_HELD
            assert said["job"] is None and "cancel" not in said["refused"] and "host" not in said["refused"]
            assert run.wait() == 1
    # Let go at the block's end, in this process that still runs: a run of the whole fleet goes on.
    assert locks.locks_held() == before
    after = start("after", command="aw deploy", steps=[{}])
    assert after.first("taken")["locks"] == ["fleet:exclusive"]
    after.go(0)
    assert after.wait() == 0


# ---------------------------------------------------------------- a refusal never fails on what it reads ----


@pytest.mark.parametrize("record", ["not a record", "no such job", "an ended job", "a job that holds another lock"])
def test_a_refusal_whose_holder_cannot_be_told_says_so_and_never_fails(start, home, state, record) -> None:
    other = None
    if record == "not a record":
        written = b"{not json\n"
    elif record == "no such job":
        written = json.dumps({"job": "0123456789abcdef"}).encode() + b"\n"
    elif record == "an ended job":
        ended = start("ended", machines=[("pve", "gamma")], command="aw deploy gamma")
        assert ended.wait() == 0
        written = json.dumps({"job": ended.first("taken")["taken"]}).encode() + b"\n"
    else:
        other = start("other", machines=[("pve", "beta")], command="aw deploy beta", steps=[{}])
        written = json.dumps({"job": other.first("taken")["taken"]}).encode() + b"\n"
    with _held_by_hand(home, state / paths.LOCKS / "machine-pve@alpha", written):
        refused = start("refused", machines=[("pve", "alpha")])
        said = refused.first("refused")
        assert (said["refused"], said["job"]) == (STARTING_OR_ENDING, None)
        assert refused.wait() == 1 and "Traceback" not in refused.err
    if other is not None:
        other.go(0)
        assert other.wait() == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens what a file's mode forbids")
def test_a_refusal_whose_holder_s_lock_cannot_be_read_says_the_error_and_never_fails(start, state) -> None:
    # The holder runs, and its job's lock cannot be opened for a probe (its mode): an error, said, never a traceback and
    # never a holder taken for gone (review/code/C21.md 1, C6's _running).
    holder = start("holder", machines=[("pve", "alpha")], steps=[{}])
    held = state / paths.JOBS / holder.first("taken")["taken"] / jobs.LOCK
    held.chmod(0)
    try:
        refused = start("refused", machines=[("pve", "alpha")])
        said = refused.first("refused")
        assert (said["refused"], said["job"]) == (UNREAD.format(why="Permission denied"), None)
        assert refused.wait() == 1 and "Traceback" not in refused.err
    finally:
        held.chmod(0o600)
    holder.go(0)
    assert holder.wait() == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads what a folder's mode forbids")
def test_a_refusal_whose_holder_s_job_folder_cannot_be_read_says_the_error_on_every_python(start, state) -> None:
    # The holder's job folder at mode 0: on Python 3.14 Path.is_file() took that for no record, and the refusal said
    # "starting or ending" where 3.12 and 3.13 said the error (review/code/C23.md 7, job.py's find).
    holder = start("holder", machines=[("pve", "alpha")], steps=[{}])
    folder = state / paths.JOBS / holder.first("taken")["taken"]
    folder.chmod(0)
    try:
        refused = start("refused", machines=[("pve", "alpha")])
        said = refused.first("refused")
        assert (said["refused"], said["job"]) == (UNREAD.format(why="Permission denied"), None)
        assert refused.wait() == 1 and "Traceback" not in refused.err
    finally:
        folder.chmod(0o700)
    holder.go(0)
    assert holder.wait() == 0


def test_a_refusal_whose_holder_s_lock_meets_a_descriptor_limit_says_so(start, own_job, state, monkeypatch) -> None:
    holder = start("holder", machines=[("pve", "alpha")], steps=[{}])
    held = os.fspath(state / paths.JOBS / holder.first("taken")["taken"] / jobs.LOCK)
    real = os.open

    def limited(where, *given, **named):
        if os.fspath(where) == held:
            raise OSError(errno.EMFILE, "Too many open files")
        return real(where, *given, **named)

    monkeypatch.setattr(os, "open", limited)
    with pytest.raises(locks.Held) as refused:
        locks.take(own_job, "machines", [("pve", "alpha")], "machine")
    monkeypatch.undo()
    assert (refused.value.sentence, refused.value.job) == (UNREAD.format(why="Too many open files"), None)
    assert own_job.read()["locks"] == []
    holder.go(0)
    assert holder.wait() == 0


def test_a_refusal_whose_holder_s_start_no_clock_can_say_names_no_one(start, state) -> None:
    # A record someone edited: a start that is not finite, or out of the platform's range, never fails the refusal
    # (C6.md 4).
    holder = start("holder", machines=[("pve", "alpha")], steps=[{}])
    held = holder.first("taken")["taken"]
    written = state / paths.JOBS / held / "job.json"
    record = json.loads(written.read_text())
    for at, started in enumerate((1e20, float("nan"), -1e20, float("inf"))):
        written.write_text(json.dumps({**record, "started": started}))
        refused = start(f"refused{at}", machines=[("pve", "alpha")])
        said = refused.first("refused")
        assert (said["refused"], said["job"]) == (STARTING_OR_ENDING, None), started
        assert refused.wait() == 1 and "Traceback" not in refused.err
    written.write_text(json.dumps(record))
    holder.go(0)
    assert holder.wait() == 0


@pytest.mark.parametrize("record", [b'{"command": "aw host nuc"}', b'{"job": "0123456789abcdef"}', b"{}"])
def test_the_fleet_held_with_no_running_job_named_is_said_so_naming_no_command(start, home, state, record) -> None:
    # An exclusive's record stays after its write ends, and the fleet's lock is also held by holders that write none,
    # so a refusal never names a command it cannot tell is the holder's (C6.md 5).
    with _held_by_hand(home, state / paths.LOCKS / "fleet", record + b"\n"):
        for tag, kind, machines in (("named", "machines", [("pve", "alpha")]), ("whole", "fleet", [])):
            run = start(tag, kind=kind, machines=machines)
            said = run.first("refused")
            assert (said["refused"], said["job"]) == (FLEET_HELD, None)
            assert run.wait() == 1 and "Traceback" not in run.err


def test_a_refusal_whose_holder_s_record_vanishes_while_it_is_read_names_no_one(start, state) -> None:
    # The holder runs, so its job's own lock is held; then its record is gone by the time it is read, as a drop beside
    # the refusal leaves it (experiment 40, c16).
    holder = start("holder", machines=[("pve", "alpha")], steps=[{}])
    holder.first("taken")
    refused = start("refused", machines=[("pve", "alpha")], vanish=True)
    said = refused.first("refused")
    assert (said["refused"], said["job"]) == (STARTING_OR_ENDING, None)
    assert refused.wait() == 1 and "Traceback" not in refused.err
    holder.go(0)
    assert holder.wait() == 0


def test_a_lock_file_that_is_a_link_is_never_followed_and_the_run_leaves_no_job(start, state, tmp_path) -> None:
    target = tmp_path / "elsewhere"
    target.write_text("left as it is\n")
    folder = state / paths.LOCKS
    folder.mkdir(mode=0o700, parents=True)
    (folder / "machine-pve@alpha").symlink_to(target)
    run = start("linked", machines=[("pve", "alpha")])
    said = run.first("error", "taken", "refused")
    assert "error" in said and run.wait() == 2
    assert target.read_text() == "left as it is\n"
    assert jobs.listed(state / paths.JOBS) == []


# ---------------------------------------------------------------- the window before the ladder ----


@pytest.mark.parametrize("at", ["made", "taken", "ladder"])
@pytest.mark.parametrize(
    ("signame", "status", "recorded"),
    [("SIGINT", 130, (130, "Ctrl-C")), ("SIGTERM", -signal.SIGTERM, (143, "SIGTERM"))],
)
def test_a_signal_between_the_job_and_the_ladder_ends_the_run_as_the_ladder_says(
    start, state, at, signame, status, recorded
) -> None:
    # Sent by the run to itself just after its job is made, just after its locks are taken, or as the ladder starts,
    # before its handlers are set: held off until they are, never leaving a job that reads lost.
    run = start("signalled", machines=[("pve", "alpha")], signal_at=at, signal=signame, stopped=True)
    assert run.wait() == status, run.err
    [found] = jobs.listed(state / paths.JOBS)
    record = found.read()
    assert (record["outcome"], record["exit"], record["why"]) == ("cancelled", *recorded)
    assert jobs.state(found) == "cancelled"
    # Its locks went with its process.
    after = start("after", machines=[("pve", "alpha")])
    after.first("taken")
    assert after.wait() == 0


# ---------------------------------------------------------------- what a drop left ----


@pytest.mark.skipif(os.geteuid() == 0, reason="root removes what a folder's mode forbids")
def test_a_refusal_says_what_the_refused_run_s_drop_left(start, state) -> None:
    holder = start("holder", machines=[("pve", "alpha")], steps=[{}])
    held = holder.first("taken")["taken"]
    refused = start("refused", machines=[("pve", "alpha")], stuck="refused")
    said = refused.first("refused")
    assert refused.wait() == 1
    [dropped] = [each for each in refused.said() if "dropped" in each]
    folder = state / paths.JOBS / dropped["dropped"]
    try:
        assert dropped["left"] is not None
        assert (
            said["refused"]
            == f"error: alpha on pve is {_named(held, 'aw deploy alpha', state)}; this run's {dropped['left']}"
        )
        assert dropped["left"].startswith(f"job {dropped['dropped']} could not be removed: ")
        assert dropped["left"].split(": ", 1)[1].startswith(f"{folder / 'job.json'} is left (")
    finally:
        folder.chmod(0o700)
    holder.go(0)
    assert holder.wait() == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root removes what a folder's mode forbids")
def test_a_run_whose_directory_cannot_be_made_says_what_its_drop_left(start, state) -> None:
    run = start("unmade", machines=[("pve", "alpha")], stuck="make")
    said = run.first("error")
    assert run.wait() == 2
    [dropped] = [each for each in run.said() if "dropped" in each]
    try:
        assert said["error"] == "[Errno 28] No space left on device"
        assert said["notes"] == [dropped["left"]] and dropped["left"].startswith(f"job {dropped['dropped']} could not")
    finally:
        (state / paths.JOBS / dropped["dropped"]).chmod(0o700)
    # It took no lock: a run on alpha goes on.
    after = start("after", machines=[("pve", "alpha")])
    after.first("taken")
    assert after.wait() == 0


# ---------------------------------------------------------------- take, as a run's own process asks it ----


def test_a_child_is_never_handed_one_of_the_run_s_locks(own_job, state, tmp_path) -> None:
    locks.take(own_job, "machines", [("pve", "alpha")], "machine")
    # init --import's staging folder, held by its lock file (locks.folder_held).
    staged = tmp_path / "staged"
    staged.mkdir()
    folder = locks.folder_held(staged)

    async def handed_each() -> set[str]:
        ctx = SimpleNamespace(job=own_job, emit=own_job.emit, cancelled=asyncio.Event())
        refused = set()
        async with locks.section(ctx, TEMPLATE, shared=True):  # type: ignore[arg-type]
            for descriptor, name in locks.locks_held().items():
                with pytest.raises(children.LockRefused) as raised:
                    await children.start(
                        own_job,
                        [sys.executable, "-I", "-c", "pass"],
                        children.GROUP,
                        dict(os.environ),
                        DEVNULL,
                        DEVNULL,
                        DEVNULL,
                        children.PROGRAM,
                        pass_fds=(descriptor,),
                    )
                assert name in str(raised.value)
                refused.add(name)
        return refused

    try:
        handed = asyncio.run(handed_each())
    finally:
        locks.folder_let_go(folder)
    assert handed == {
        "the lock of the fleet",
        "the lock of alpha on pve",
        "the lock of the section template-pve",
        f"the lock of the folder {staged}",
    }
    assert locks.locks_held.__module__ in {holder.__module__ for holder in children.HOLDERS}


def test_a_lock_closed_on_another_thread_never_fails_a_child_s_check(state, tmp_path, monkeypatch) -> None:
    """Review 2026-12-24's O1, base-next main's EBADF in a three-VM configure: a short lock is let go on a worker
    thread (asyncio.to_thread's) between the check's copy of the locks held and its look at each, the number then
    closed and opened again for the child's own pipe. The check never reads a lock's file again by its number, so it
    neither fails with EBADF nor refuses the pipe as a lock."""
    inside, go, closed = threading.Event(), threading.Event(), threading.Event()

    def held() -> None:
        with locks.short(state, tmp_path / "file"):
            inside.set()
            go.wait(5)
        closed.set()

    worker = threading.Thread(target=held)
    worker.start()
    assert inside.wait(5)
    others, copy = children.HOLDERS
    handed: list[int] = []
    pipes: list[int] = []

    def between() -> dict:
        copied = copy()
        go.set()
        assert closed.wait(5)
        pipes.extend(os.pipe())
        handed.append(pipes[0])
        return copied

    monkeypatch.setattr(children, "HOLDERS", (others, between))
    try:
        children._refuse_locks(handed)
    finally:
        go.set()
        worker.join(5)
        for each in pipes:
            os.close(each)
    assert not [name for name in locks.locks_held().values() if "short lock" in name]


def test_a_take_refused_part_way_holds_nothing_of_what_it_took(start, own_job, state) -> None:
    # All or none: refused at beta, the fleet's lock and alpha's, taken before it, are let go before the refusal is
    # said, so that no run beside this one is refused for a lock this one no longer wants.
    beta = start("beta", machines=[("pve", "beta")], command="aw deploy beta", steps=[{}])
    beta.first("taken")
    before = dict(locks.locks_held())
    with pytest.raises(locks.Held) as refused:
        locks.take(own_job, "machines", [("pve", "beta"), ("pve", "alpha")], "machine")
    assert refused.value.lock == "machine-pve@beta"
    assert locks.locks_held() == before and jobs._key(own_job.folder) not in locks._TAKEN
    alpha = start("alpha", machines=[("pve", "alpha")])
    alpha.first("taken")
    assert alpha.wait() == 0
    beta.go(0)
    assert beta.wait() == 0
    # Nothing of the refusal is in the job's record: its locks are those it holds, none.
    assert own_job.read()["locks"] == []


def test_take_is_asked_once_by_the_run_that_made_the_job_and_held_to_its_words(own_job, state) -> None:
    for kind, machines, policy, error in (
        ("everything", [], "machine", ValueError),
        ("machines", [], "machines", ValueError),
        ("machines", "pve@alpha", "machine", TypeError),
        ("machines", [("pve",)], "machine", TypeError),
        ("machines", [("pve", "a@b")], "machine", ValueError),
    ):
        with pytest.raises(error):
            locks.take(own_job, kind, machines, policy)
    assert locks.take(own_job, "none", [("pve", "alpha")], "machine") == []
    with pytest.raises(RuntimeError, match="once"):
        locks.take(own_job, "machines", [("pve", "alpha")], "machine")
    with pytest.raises(RuntimeError, match="not this process's"):
        locks.take(jobs.Job(own_job.folder.parent / ("0" * 16)), "none", [], "machine")


def test_take_of_twenty_machines_beside_400_lock_files_and_400_ended_jobs_stays_under_a_tenth_of_a_second(
    home, state
) -> None:
    folder, jobs_dir = state / paths.LOCKS, state / paths.JOBS
    folder.mkdir(mode=0o700, parents=True)
    for at in range(400):
        (folder / f"machine-pve@m{at:03d}").touch(mode=0o600)
        ended = jobs_dir / f"{at:016x}"
        ended.mkdir(mode=0o700, parents=True)
        (ended / "lock").touch(mode=0o600)
        record = {"id": ended.name, "started": 1.0, "outcome": "succeeded", "exit": 0, "locks": []}
        (ended / "job.json").write_text(json.dumps(record))
    seconds = []
    for _ in range(5):
        timed = subprocess.run(
            [sys.executable, "-I", "-c", TIMED, str(LIB), str(jobs_dir), "20"],
            capture_output=True,
            text=True,
            env=environment(home),
            timeout=60,
            check=True,
        )
        said = json.loads(timed.stdout)
        assert said["taken"] == 21
        seconds.append(said["seconds"])
    assert statistics.median(seconds) < 0.1, seconds


# ---------------------------------------------------------------- the rules, by scans ----


def _docstrings(tree: ast.AST) -> set[int]:
    """The ids of the string nodes that are docstrings, or a string standing alone as a statement."""
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }


def _code_words(source: str) -> list[tuple[int, str]]:
    """What a module names in code, by line: its names, attributes, arguments, functions and strings, never a
    docstring or a comment."""
    tree = ast.parse(source)
    skipped = _docstrings(tree)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.append((node.lineno, node.id))
        elif isinstance(node, ast.Attribute):
            found.append((node.lineno, node.attr))
        elif isinstance(node, ast.arg):
            found.append((node.lineno, node.arg))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.append((node.lineno, node.name))
        elif isinstance(node, ast.alias):
            found.append((getattr(node, "lineno", 0), node.asname or node.name))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skipped:
            found.append((node.lineno, node.value))
    return found


def _new_modules() -> list[Path]:
    return sorted(path for sub in NEW for path in (LIB / "claude_vm" / sub).rglob("*.py"))


def test_the_locks_keep_no_pid_and_read_no_process() -> None:
    text = LOCKS_PY.read_text()
    kept = [(line, word) for line, word in _code_words(text) if re.search(r"pid|kill|lstart|getppid", word, re.I)]
    assert kept == [], "a lock is the kernel's: no pid kept, none signalled, no process read to decide one"
    assert _reads_a_process("claude_vm/runs/locks.py", text) == []
    # test_aw_job.py's scan of every module of runs/ reaches this one too.
    assert LOCKS_PY in [path for path in repo_files("lib/claude_vm/runs", untracked=True) if path.suffix == ".py"]


# What names the locks' folder in fleet/paths.py: the name beneath the state folder, and the function that joins it.
FOLDER_NAMES = ("LOCKS", "locks_dir")
# The folder's own name, as a path's text would spell it.
FOLDER = "locks"
# What joins a path from its parts, of which the folder's literal name may be one.
JOINS = ("join", "joinpath", "Path", "PurePath", "PosixPath")
# The module that names the state folder's parts, the locks' folder among them, by their own constants.
PATHS_PY = "fleet/paths.py"
# What takes a POSIX lock, which nothing of the new engine takes: every lock is a flock.
POSIX_LOCKS = re.compile(r"F_(OFD_)?SETLKW?(64)?|lockf")


def _the_folder(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == FOLDER


def _flocks_and_lock_folders(rel: str, source: str) -> set[str]:
    """What a module does that only the locks may: a flock taken, by any import of it, or a POSIX lock; the locks'
    folder named, by paths.py's names (an attribute of the module, however it is imported, or a name imported from
    it), or by its literal name in a path (an operand of /, a part a join takes, or a path's text). paths.py itself
    names its own. A docstring is no path."""
    tree = ast.parse(source)
    modules, names, flocks = set(), set(), {"flock"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "claude_vm.fleet":
            modules |= {alias.asname or alias.name for alias in node.names if alias.name == "paths"}
        if isinstance(node, ast.ImportFrom) and node.module == "claude_vm.fleet.paths":
            names |= {alias.asname or alias.name for alias in node.names if alias.name in FOLDER_NAMES}
        if isinstance(node, ast.ImportFrom) and node.module == "fcntl":
            flocks |= {alias.asname or alias.name for alias in node.names if alias.name == "flock"}
        if isinstance(node, ast.Import):
            modules |= {alias.asname or alias.name for alias in node.names if alias.name == "claude_vm.fleet.paths"}
    skipped = _docstrings(tree)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in flocks:
            found.add("a flock")
        named = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", getattr(node, "name", None))
        if isinstance(node, (ast.Attribute, ast.Name, ast.alias)) and POSIX_LOCKS.fullmatch(named or ""):
            found.add("a POSIX lock")
        if isinstance(node, ast.Attribute) and node.attr in FOLDER_NAMES and ast.unparse(node.value) in modules:
            found.add("the locks' folder")
        if isinstance(node, ast.Name) and (node.id in names or (rel.endswith(PATHS_PY) and node.id == "LOCKS")):
            found.add("the locks' folder")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            if _the_folder(node.left) or _the_folder(node.right):
                found.add("the locks' folder")
        joined = getattr(node, "func", None)
        if isinstance(node, ast.Call) and getattr(joined, "attr", getattr(joined, "id", "")) in JOINS:
            if any(_the_folder(arg) for arg in node.args):
                found.add("the locks' folder")
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skipped:
            if re.search(rf"(^|/){FOLDER}(/|\Z)", node.value) and "/" in node.value:
                found.add("the locks' folder")
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and _the_folder(node.value) and not rel.endswith(PATHS_PY):
            found.add("the locks' folder")
    return found


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("fcntl.flock(fd, fcntl.LOCK_EX)", {"a flock"}),
        ("from fcntl import flock\nflock(fd, 2)", {"a flock"}),
        ("from claude_vm.fleet import paths\nfolder = state / paths.LOCKS", {"the locks' folder"}),
        ("from claude_vm.fleet import paths as p\nfolder = p.locks_dir(where)", {"the locks' folder"}),
        ("import claude_vm.fleet.paths\nclaude_vm.fleet.paths.locks_dir(where)", {"the locks' folder"}),
        ("from claude_vm.fleet.paths import locks_dir\nlocks_dir(where)", {"the locks' folder"}),
        ("from claude_vm.fleet.paths import LOCKS as THERE\nfolder = state / THERE", {"the locks' folder"}),
        # The table's column of the locks a verb takes is no folder.
        ("LOCKS = ('machines', 'fleet', 'none', 'words')\nx = words.LOCKS", set()),
        # A flock by another name, a POSIX lock, and the folder by its literal name (C6.md 6).
        ("from fcntl import flock as hold\nhold(fd, 2)", {"a flock"}),
        ("fcntl.fcntl(fd, fcntl.F_SETLKW, data)", {"a POSIX lock"}),
        ("fcntl.fcntl(fd, fcntl.F_OFD_SETLK, data)", {"a POSIX lock"}),
        ("from fcntl import lockf\nlockf(fd, 2)", {"a POSIX lock"}),
        ("os.open(state / 'locks' / 'machine-pve@alpha', os.O_RDWR)", {"the locks' folder"}),
        ("folder = paths.state(home) / 'locks'", {"the locks' folder"}),
        ("os.path.join(state, 'locks')", {"the locks' folder"}),
        ("Path(state, 'locks', 'fleet')", {"the locks' folder"}),
        ("path = f'{state}/locks/fleet'", {"the locks' folder"}),
        # The folder by a constant of a module's own, which only paths.py may hold (review/code/C7.md 4).
        ("_FOLDER = 'locks'\nfolder = Path(state) / _FOLDER", {"the locks' folder"}),
        ("FOLDER: str = 'locks'", {"the locks' folder"}),
        # A record's field and a docstring are no folder.
        ("held = record.get('locks')", set()),
        ("record = {'locks': []}", set()),
        ('"""The state folder\'s locks/ holds them."""', set()),
    ],
)
def test_the_scan_sees_a_flock_and_the_locks_folder(source, found) -> None:
    assert _flocks_and_lock_folders("lib/claude_vm/x.py", source) == found


# The updater, root's program apart on a control VM, which imports nothing of the engine: one request at a time, by a
# flock on a file of the releases' folder only root may open, and one write of the key files, by one in theirs
# (tests/unit/test_control_updater.py).
UPDATER = "lib/claude_vm/control/updater/updater.py"
KEY_LINES = "lib/claude_vm/guest/helper/keylines.py"
# The helper's signin-start, root's on a machine: one start of a keeper's unit at a time, by a flock on
# /run/aw-signin.lock, never removed (card F26; tests/unit/test_aw_signin_unit.py).
SIGNIN = "lib/claude_vm/guest/helper/signin.py"
# The helper's marker-look, marker-swap and marker-drop, root's on a machine: the add-on's compare-and-write, by a flock
# on the marker's folder held for the comparison and the change (card L20; tests/unit/test_aw_marker_swap.py).
MARKER = "lib/claude_vm/guest/helper/marker.py"
# The helper's run-hold, root's on a machine: the add-on's run lock, by a flock on /run/agent-warehouse/run.lock held by
# a session the run keeps, never removed (card L20a; tests/unit/test_aw_run_lock.py).
RUN_LOCK = "lib/claude_vm/guest/helper/runlock.py"


def test_only_the_locks_and_the_job_take_a_flock_and_only_the_locks_name_their_folder() -> None:
    flocks, folders, posix = set(), set(), set()
    for path in _new_modules():
        rel = path.relative_to(REPO).as_posix()
        found = _flocks_and_lock_folders(rel, path.read_text())
        if "a flock" in found:
            flocks.add(rel)
        if "the locks' folder" in found:
            folders.add(rel)
        if "a POSIX lock" in found:
            posix.add(rel)
    held = {"lib/claude_vm/runs/job.py", "lib/claude_vm/runs/locks.py", UPDATER, KEY_LINES, SIGNIN, MARKER, RUN_LOCK}
    assert flocks == held
    assert folders == {"lib/claude_vm/fleet/paths.py", "lib/claude_vm/runs/locks.py"}
    assert posix == set(), "every lock is a flock: a POSIX lock is the process's, and a close of any descriptor ends it"


# What removes a file or a folder, takes it from its name or puts another file at a name, or writes another over it: a
# lock file is never removed (C6.md 1), nor moved (review/code/C7.md 4), nor copied over (review/code/C24.md 2).
REMOVES = {
    "unlink",
    "remove",
    "rmtree",
    "rmdir",
    "removedirs",
    "rename",
    "renames",
    "replace",
    "move",
    "copyfile",
    "copy",
    "copy2",
}
# The modules a function of REMOVES may be imported from under a name of a module's own.
REMOVERS_FROM = ("os", "shutil", "pathlib")


def _assigned(tree: ast.AST) -> list[tuple[str, ast.AST | None]]:
    """Each name a module binds by an assignment, with the value bound."""
    found: list[tuple[str, ast.AST | None]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            found += [(target.id, node.value) for target in node.targets if isinstance(target, ast.Name)]
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name):
            found.append((node.target.id, node.value))
    return found


def _removers(tree: ast.AST) -> set[str]:
    """The names a module calls a function of REMOVES by: its own, one imported from os, shutil or pathlib under
    another (from shutil import rmtree as wipe), and one bound to such a function (wipe = shutil.rmtree)."""
    names = set(REMOVES)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in REMOVERS_FROM:
            names |= {alias.asname or alias.name for alias in node.names if alias.name in REMOVES}
    assigned = _assigned(tree)
    grown = True
    while grown:
        grown = False
        for name, value in assigned:
            removes = (isinstance(value, ast.Attribute) and value.attr in REMOVES) or (
                isinstance(value, ast.Name) and value.id in names
            )
            if name not in names and removes:
                names.add(name)
                grown = True
    return names


def _a_removal(node: ast.AST, removers: set[str]) -> bool:
    """Whether node calls a function of REMOVES: a method by its name, or a function by any name the module has for
    one."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    return (isinstance(func, ast.Attribute) and func.attr in REMOVES) or (
        isinstance(func, ast.Name) and func.id in removers
    )


def _removing(source: str) -> list[tuple[int, str]]:
    """Each call of source that removes, moves or writes over a file, by its line and what it calls."""
    tree = ast.parse(source)
    removers = _removers(tree)
    return [(node.lineno, ast.unparse(node.func)) for node in ast.walk(tree) if _a_removal(node, removers)]


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("os.unlink(path)", [(1, "os.unlink")]),
        ("path.unlink(missing_ok=True)", [(1, "path.unlink")]),
        ("shutil.rmtree(folder)", [(1, "shutil.rmtree")]),
        ("os.replace(other, path)", [(1, "os.replace")]),
        ("shutil.move(path, elsewhere)", [(1, "shutil.move")]),
        ("from shutil import copyfile\ncopyfile(other, path)", [(2, "copyfile")]),
        ("shutil.copy(other, path)", [(1, "shutil.copy")]),
        ("shutil.copy2(other, path)", [(1, "shutil.copy2")]),
        # A remover under a name of the module's own (review/code/C24.md 1).
        ("from os import unlink as drop\ndrop(path)", [(2, "drop")]),
        ("drop = os.unlink\ndrop(path)", [(2, "drop")]),
        ("drop = Path.unlink\nagain = drop\nagain(path)", [(3, "again")]),
        ("os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)", []),
        ("from os import open as opened\nopened(path, os.O_RDWR)", []),
    ],
)
def test_the_scan_sees_a_file_removed_moved_or_written_over(source, found) -> None:
    assert _removing(source) == found


def test_the_locks_remove_no_file() -> None:
    # A flock is held on the file, not on its name: a file unlinked or moved under its holder lets the next run create
    # one and take the same lock beside the first. Only this module names the locks' folder, so nothing else reaches
    # one.
    assert _removing(LOCKS_PY.read_text()) == []


# What paths.py makes the folders that hold every lock file by: the state folder, and the locks' folder beneath it.
HOLDING = ("state", "locks_dir")
# What paths.py makes a fleet's home by, whose field `state` is the state folder (paths.state gives it).
HOME, STATE_FIELD = "home", "state"
# A type annotation that names paths.py's Home, however it is spelt.
A_HOME = re.compile(r"\bHome\b")
# What a path is wrapped in, or a method of it gives, that still names the same folder.
SAME_FOLDER = ("Path", "PurePath", "PosixPath", "str", "fspath", "realpath", "abspath", "resolve", "absolute")


def _imported_from(rel: str, node: ast.ImportFrom) -> str:
    """The module an import of the file rel (lib/claude_vm/...) names, a relative one made absolute."""
    if not node.level:
        return node.module or ""
    package = rel.removesuffix(".py").split("/")[1:-1]
    return ".".join([*package[: len(package) - node.level + 1], *([node.module] if node.module else [])])


def _homes_annotated(tree: ast.AST) -> set[str]:
    """The names a module annotates as a Home: an argument's, or a name's own annotation."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and node.annotation is not None and A_HOME.search(ast.unparse(node.annotation)):
            found.add(node.arg)
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if A_HOME.search(ast.unparse(node.annotation)):
                found.add(node.target.id)
    return found


def _removes_a_folder_of_the_locks(rel: str, source: str) -> list[int]:
    """The lines of each call of the file rel that removes, moves or writes over the state folder or the locks' folder
    as paths.py makes them (an attribute of the module, however it is imported, a name imported from it, or a Home's
    state), given whole, wrapped as a path or a string, or by a name the module binds to one; the remover by any name
    the module has for it."""
    tree = ast.parse(source)
    modules, names, homes_made = set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and _imported_from(rel, node) == "claude_vm.fleet":
            modules |= {alias.asname or alias.name for alias in node.names if alias.name == "paths"}
        if isinstance(node, ast.ImportFrom) and _imported_from(rel, node) == "claude_vm.fleet.paths":
            names |= {alias.asname or alias.name for alias in node.names if alias.name in HOLDING}
            homes_made |= {alias.asname or alias.name for alias in node.names if alias.name == HOME}
        if isinstance(node, ast.Import):
            modules |= {alias.asname or alias.name for alias in node.names if alias.name == "claude_vm.fleet.paths"}
    bound: set[str] = set()
    homes = _homes_annotated(tree)

    def a_home(node: ast.AST | None) -> bool:
        if isinstance(node, ast.Name):
            return node.id in homes
        if not isinstance(node, ast.Call):
            return False
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == HOME and ast.unparse(func.value) in modules:
            return True
        return isinstance(func, ast.Name) and func.id in homes_made

    def holding(node: ast.AST | None) -> bool:
        if isinstance(node, ast.Name):
            return node.id in bound
        if isinstance(node, ast.Attribute) and node.attr == STATE_FIELD:
            return a_home(node.value)
        if not isinstance(node, ast.Call):
            return False
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in HOLDING and ast.unparse(func.value) in modules:
            return True
        if isinstance(func, ast.Name) and func.id in names:
            return True
        if getattr(func, "attr", getattr(func, "id", "")) not in SAME_FOLDER:
            return False
        if isinstance(func, ast.Attribute) and not node.args:
            return holding(func.value)
        return bool(node.args) and holding(node.args[0])

    assigned = _assigned(tree)
    grown = True
    while grown:
        grown = False
        for name, value in assigned:
            if name not in homes and a_home(value):
                homes.add(name)
                grown = True
            if name not in bound and holding(value):
                bound.add(name)
                grown = True
    removers = _removers(tree)
    found = []
    for node in ast.walk(tree):
        if not _a_removal(node, removers):
            continue
        assert isinstance(node, ast.Call)
        given = [*node.args, *(keyword.value for keyword in node.keywords)]
        if isinstance(node.func, ast.Attribute):
            given.append(node.func.value)
        if any(holding(each) for each in given):
            found.append(node.lineno)
    return found


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("from claude_vm.fleet import paths\nshutil.rmtree(paths.state(home))", [2]),
        # A remover under a name of the module's own, and a Home's state (review/code/C24.md 1).
        ("from shutil import rmtree as wipe\nfrom claude_vm.fleet import paths\nwipe(paths.state(home))", [3]),
        ("from claude_vm.fleet import paths\nwipe = shutil.rmtree\nwipe(paths.state(home))", [3]),
        ("from claude_vm.fleet import paths\ndef clean(home: paths.Home):\n    shutil.rmtree(home.state)", [3]),
        ("from claude_vm.fleet.paths import Home\ndef clean(where: Home | None):\n    os.rmdir(where.state)", [3]),
        ("from claude_vm.fleet import paths\nwhere = paths.home(root)\nshutil.rmtree(where.state)", [3]),
        ("from claude_vm.fleet.paths import home\nshutil.rmtree(home(root).state)", [2]),
        ("from claude_vm.fleet import paths\nwhere = paths.home(root)\nthere = where.state\nthere.rmdir()", [4]),
        ("shutil.rmtree(record.state)", []),
        ("def clean(home):\n    shutil.rmtree(home.state)", []),
        ("from ..fleet import paths\nshutil.rmtree(paths.state(home))", [2]),
        ("from ..fleet.paths import locks_dir\nos.rmdir(locks_dir(home))", [2]),
        ("from claude_vm.fleet import paths\nwhere = paths.state(home)\nshutil.rmtree(where)", [3]),
        ("from claude_vm.fleet import paths\nwhere = paths.state(home)\nthere = Path(where)\nthere.rmdir()", [4]),
        ("from claude_vm.fleet import paths as p\nPath(p.state(home)).resolve().rmdir()", [2]),
        ("import claude_vm.fleet.paths\nos.rmdir(claude_vm.fleet.paths.locks_dir(home))", [2]),
        ("from claude_vm.fleet.paths import locks_dir\nshutil.move(str(locks_dir(home)), elsewhere)", [2]),
        ("from claude_vm.fleet.paths import state as s\nos.replace(other, s(home))", [2]),
        # A folder beneath them is no folder of the locks: a job's, the logs'.
        ("from claude_vm.fleet import paths\nshutil.rmtree(paths.jobs_dir(home) / job_id)", []),
        ("from claude_vm.fleet import paths\nshutil.rmtree(paths.state(home) / 'logs')", []),
        ("from claude_vm.fleet import paths\nwhere = paths.state(home)\nprint(where)", []),
        ("shutil.rmtree(state)", []),
    ],
)
def test_the_scan_sees_the_state_folder_or_the_locks_folder_removed(source, found) -> None:
    assert _removes_a_folder_of_the_locks("lib/claude_vm/engine/x.py", source) == found


def test_a_relative_import_is_read_from_the_file_s_own_package() -> None:
    def imported(rel: str, line: str) -> str:
        [node] = ast.parse(line).body
        assert isinstance(node, ast.ImportFrom)
        return _imported_from(rel, node)

    assert imported("lib/claude_vm/engine/x.py", "from ..fleet import paths") == "claude_vm.fleet"
    assert imported("lib/claude_vm/fleet/x.py", "from . import paths") == "claude_vm.fleet"
    assert imported("lib/claude_vm/fleet/x.py", "from .paths import state") == "claude_vm.fleet.paths"
    assert imported("lib/claude_vm/fleet/__init__.py", "from .paths import state") == "claude_vm.fleet.paths"
    assert imported("lib/claude_vm/guest/helper/x.py", "from ...fleet import paths") == "claude_vm.fleet"


def test_no_module_of_the_new_engine_removes_the_state_folder_or_the_locks_folder() -> None:
    # The rule's second half (C6.md 1, review/code/C7.md 4): a lock file is never removed, nor locks/, nor the state
    # folder that holds it, from any module, since a flock is held on the file and a run beside a removed one makes a
    # new file of the same name and takes the same lock.
    found = {}
    for path in _new_modules():
        rel = path.relative_to(REPO).as_posix()
        lines = _removes_a_folder_of_the_locks(rel, path.read_text())
        if lines:
            found[rel] = lines
    assert found == {}


def test_a_machine_s_lock_is_named_from_its_host_and_its_name_alone() -> None:
    tree = ast.parse(LOCKS_PY.read_text())
    [function] = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "machine_lock"]
    assert [arg.arg for arg in function.args.args] == ["host", "name"]
    named = [
        (line, word)
        for line, word in _code_words(LOCKS_PY.read_text())
        if re.search(r"identity|uuid|smbios|\bvmid\b|alias|address|resolved", word, re.I)
    ]
    assert named == [], "a machine's lock is its host's and its name's: never an identity, an ID or an address"


def test_nothing_of_the_new_engine_asks_whether_a_lock_is_held_with_f_getlk() -> None:
    # F_GETLK does not see a flock on Linux, but on NFSv3 (experiment 40): a LOCK_NB attempt, /proc/locks or lsof.
    asking = {
        path.relative_to(REPO).as_posix()
        for path in _new_modules()
        if any(re.fullmatch(r"F_(OFD_)?GETLK(64)?|lockf", word) for _, word in _code_words(path.read_text()))
    }
    assert asking == set()


def _truncating(source: str) -> list[int]:
    """The lines of source that could truncate a file, in any spelling: a truncate or O_TRUNC named, Path's
    write_text and write_bytes, and every open but os.open (the builtin's and Path's mode "w" truncates)."""
    words = r"f?truncate|O_TRUNC|write_text|write_bytes"
    found = {line for line, word in _code_words(source) if re.fullmatch(words, word)}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
            found.add(node.lineno)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "open":
            if ast.unparse(node.func.value) != "os":
                found.add(node.lineno)
    return sorted(found)


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ('path.write_text("x")', [1]),
        ('Path(p).write_bytes(b"x")', [1]),
        ('path.open("w")', [1]),
        ('open(p, "w")', [1]),
        ("os.ftruncate(fd, 0)", [1]),
        ("os.open(p, os.O_RDWR | os.O_TRUNC)", [1]),
        ("os.open(p, os.O_RDWR | os.O_CREAT)", []),
        ("os.pwrite(fd, line, 0)", []),
    ],
)
def test_the_scan_sees_a_truncate_in_any_spelling(source, found) -> None:
    assert _truncating(source) == found


def test_the_holder_s_record_is_written_without_a_truncate(own_job, state) -> None:
    assert _truncating(LOCKS_PY.read_text()) == [], "a lock file is opened with os.open alone, which truncates nothing"
    # A machine's lock over a longer record: its first line is the run's, and the longer's tail is left after it, so
    # that a reader of the first line never reads what the longer left (C6.md 3).
    # The fleet's, by an exclusive's write: a longer record, then a shorter one.
    with locks.exclusive(state, "aw vault --rotate"):
        pass
    with locks.exclusive(state, "aw host a"):
        written = (state / paths.LOCKS / "fleet").read_bytes()
    assert written.startswith(b'{"command": "aw host a"}\n') and len(written) > len(b'{"command": "aw host a"}\n')
    # And a machine's, by a run's take, over a longer record left there.
    folder = state / paths.LOCKS
    longer = json.dumps({"job": "f" * 16, "left": "x" * 200}).encode() + b"\n"
    (folder / "machine-pve@alpha").write_bytes(longer)
    locks.take(own_job, "machines", [("pve", "alpha")], "machine")
    written = (folder / "machine-pve@alpha").read_bytes()
    assert written.startswith(json.dumps({"job": own_job.id}).encode() + b"\n") and len(written) == len(longer)


# The modules that name RUN_LOCK or ATTENDED in code, each with why; and mcp/, the 2.x agents' server, which sets both
# on the just line it runs. Anywhere else an exported one could change a run past the dispatch (review/code/H20.md 2).
NAMES_THE_TWO = {
    "lib/claude_vm/cli/before.py": "the dispatch's door: it reads neither from the environment, and says so",
    "lib/claude_vm/schema/words.py": "the help of --attended, whose fate for an agent is ATTENDED",
}


def _names_the_two(source: str) -> list[int]:
    return [line for line, word in _code_words(source) if re.search(r"\bRUN_LOCK\b|\bATTENDED\b", word)]


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ('os.environ.get("RUN_LOCK")', [1]),
        ('attended = environ.get("ATTENDED") == "1"', [1]),
        ("ATTENDED = fixed(None)", [1]),
        ("x = run.attended", []),
        ('"""An exported RUN_LOCK or ATTENDED changes nothing."""', []),
        ("# RUN_LOCK", []),
    ],
)
def test_the_scan_sees_run_lock_and_attended_in_code(source, found) -> None:
    assert _names_the_two(source) == found


def test_no_module_of_the_new_engine_names_run_lock_or_attended_in_code_but_the_two_listed() -> None:
    naming = set()
    for path in repo_files("lib/claude_vm", untracked=True):
        rel = path.relative_to(REPO).as_posix()
        if path.suffix != ".py" or rel.startswith("lib/claude_vm/mcp/"):
            continue
        if _names_the_two(path.read_text()):
            naming.add(rel)
    assert naming <= set(NAMES_THE_TWO), "an exported RUN_LOCK or ATTENDED changes nothing past the dispatch"
    assert all(reason.strip() for reason in NAMES_THE_TWO.values())
    assert [rel for rel in NAMES_THE_TWO if not (REPO / rel).is_file()] == []


def test_the_sections_are_their_owners_and_a_section_s_name_is_a_word_and_a_host(own_job) -> None:
    ctx = SimpleNamespace(job=own_job, emit=own_job.emit, cancelled=asyncio.Event())

    async def enter(name: str) -> None:
        async with locks.section(ctx, name):  # type: ignore[arg-type]
            pass

    wrong = ("fleet", "machine-pve@alpha", "template-", "-pve", "template-PVE", "template-pve\n", "a/b-pve")
    # A section's word is one runs/lock_sets.py names: never one a card makes up, as the desk was.
    for name in (*wrong, "vmid-pve", "desk-pve", "nextids-pve"):
        with pytest.raises(ValueError):
            asyncio.run(enter(name))
    assert [lock_sets.section_name(word, "pve") for word in lock_sets.SECTIONS] == [NEXTID, TEMPLATE]
    asyncio.run(enter(TEMPLATE))
    assert oct((own_job.folder.parent.parent / paths.LOCKS / TEMPLATE).stat().st_mode & 0o777) == oct(0o600)


def test_a_flock_refusal_is_the_only_error_read_as_held(tmp_path) -> None:
    # Anything but EAGAIN/EWOULDBLOCK from flock is the filesystem's error, raised as itself, never a refusal.
    path = tmp_path / "lock"
    held = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        assert locks._try(held, fcntl.LOCK_EX)
        other = os.open(path, os.O_RDWR)
        try:
            assert not locks._try(other, fcntl.LOCK_EX)
        finally:
            os.close(other)
    finally:
        os.close(held)
    closed = os.open(path, os.O_RDONLY)
    os.close(closed)
    with pytest.raises(OSError) as raised:
        locks._try(closed, fcntl.LOCK_EX)
    assert raised.value.errno == errno.EBADF


# ---------------------------------------------------------------- what differs within one process (X40a) ----

# A file's short lock held by a process of the test's, as a write of the fleet's files holds it, until the test closes
# standard input.
SHORT_HELD = r"""
import sys
sys.path.insert(0, sys.argv[1])
from claude_vm.runs import locks
with locks.short(sys.argv[2], sys.argv[3]):
    print("held", flush=True)
    sys.stdin.read()
"""

# A counter in a file read, raised by one and written back, so many times, each under the file's short lock.
COUNTED = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from claude_vm.runs import locks
state, counter = sys.argv[2], Path(sys.argv[3])
for _ in range(int(sys.argv[4])):
    with locks.short(state, counter):
        now = int(counter.read_text())
        time.sleep(0.002)
        counter.write_text(str(now + 1))
"""


@contextlib.contextmanager
def _opens_of(*watched: Path) -> Iterator[list[str]]:
    """Every os.open of one of watched, by its real path, while the block runs."""
    real = {os.path.realpath(path) for path in watched}
    opened: list[str] = []
    open_ = os.open

    def counting(path, *given, **named):
        if os.path.realpath(os.fspath(path)) in real:
            opened.append(os.fspath(path))
        return open_(path, *given, **named)

    os.open = counting
    try:
        yield opened
    finally:
        os.open = open_


def test_a_lock_this_process_holds_is_never_opened_again_by_a_probe_a_read_or_a_second_take(own_job, state) -> None:
    # On macOS's NFS a flock is the process's: a second descriptor of a held lock file takes it again, and its close
    # lets the first go (X40a, c19 and c06). So the process that holds a lock answers every question of it from what it
    # holds: its holder's record read through the held descriptor, whether it is held exclusively, and a second take
    # of it refused, as it is on every other system, without opening the file.
    assert locks.take(own_job, locks.MACHINES, [("pve", "alpha")], "machine") == [
        "fleet:shared",
        "machine-pve@alpha:exclusive",
    ]
    fleet, alpha = state / paths.LOCKS / locks.FLEET, state / paths.LOCKS / "machine-pve@alpha"
    second = jobs.create(state / paths.JOBS, "deploy", "aw deploy alpha", "pve", [], {"kind": "terminal"}, True)
    try:
        with _opens_of(fleet, alpha) as opened:
            assert locks._record(alpha) == {"job": own_job.id}
            assert locks._held_exclusively(alpha) and not locks._held_exclusively(fleet)
            named = locks._refusal(state, "machine-pve@alpha", fcntl.LOCK_EX, "this run")
            assert named.job == own_job.id and named.lock == "machine-pve@alpha"
            with pytest.raises(locks.Held) as refused:
                locks.take(second, locks.MACHINES, [("pve", "alpha")], "machine")
            assert refused.value.lock == locks.FLEET and second.read()["locks"] == []
            with pytest.raises(locks.Held, match="runs on machines of this fleet are under way"):
                locks.take(second, locks.MACHINES, [], "machine")
            with pytest.raises(locks.Held, match="runs on machines of this fleet are under way"):
                with locks.exclusive(state, "aw host nuc"):
                    pytest.fail("the fleet was taken again by the process that holds it")
            with pytest.raises(RuntimeError, match="never opens that lock file again"):
                locks._open(alpha)
            assert jobs.lock_held(own_job) and jobs.state(own_job) == "running"
        assert opened == []
    finally:
        jobs.drop(second)
    assert not _free(alpha) and not _free(fleet)


def test_an_exclusive_write_and_the_releases_answer_for_their_own_lock_without_opening_it(state, tmp_path) -> None:
    fleet = state / paths.LOCKS / locks.FLEET
    with locks.exclusive(state, "aw host nuc"):
        with _opens_of(fleet) as opened:
            assert locks._record(fleet) == {"command": "aw host nuc"}
            with pytest.raises(locks.Held, match="held for one write"):
                with locks.exclusive(state, "aw vault --rotate"):
                    pytest.fail("the fleet was taken again by the process that holds it")
        assert opened == []
        assert not _free(fleet)
    releases = tmp_path / "releases"
    releases.mkdir()
    with locks.releases(releases) as first:
        assert first
        with _opens_of(releases / locks.RELEASES_LOCK) as opened, locks.releases(releases) as again:
            assert not again
        assert opened == []
        assert not _free(releases / locks.RELEASES_LOCK)
    assert _free(releases / locks.RELEASES_LOCK)


def _free(path: Path) -> bool:
    """Whether another process finds path's lock free to take exclusively."""
    tried = subprocess.run(
        [sys.executable, "-I", "-c", TRY, str(path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return tried.stdout.strip() == "free"


@contextlib.contextmanager
def _flock_of_the_process() -> Iterator[None]:
    """fcntl.flock as macOS's NFS takes it (X40a, c19): a lock the process holds by one descriptor is taken again by
    another without conflict."""
    flock, held = fcntl.flock, set()

    def taken(descriptor: int, operation: int) -> None:
        found = os.fstat(descriptor)
        key = (found.st_dev, found.st_ino)
        if operation & fcntl.LOCK_UN:
            held.discard(key)
        elif key in held:
            return
        flock(descriptor, operation)
        if not operation & fcntl.LOCK_UN:
            held.add(key)

    fcntl.flock = taken
    try:
        yield
    finally:
        fcntl.flock = flock


def test_two_tasks_of_one_run_in_one_section_go_one_after_the_other(own_job) -> None:
    # On macOS's NFS two tasks of one process would both take a section's flock, and the first to leave would let the
    # other's go: a section's in-process entry comes first, so the file's lock only ever stands between processes.
    ctx = SimpleNamespace(job=own_job, emit=own_job.emit, cancelled=asyncio.Event())
    seen: list[tuple[str, str]] = []
    before = dict(locks.locks_held())

    async def inside(task: str) -> None:
        async with locks.section(ctx, TEMPLATE):  # type: ignore[arg-type]
            seen.append((task, "in"))
            await asyncio.sleep(0.2)
            seen.append((task, "out"))

    async def both() -> None:
        await asyncio.gather(inside("a"), inside("b"))

    with _flock_of_the_process():
        asyncio.run(both())
    assert seen in ([("a", "in"), ("a", "out"), ("b", "in"), ("b", "out")],
                    [("b", "in"), ("b", "out"), ("a", "in"), ("a", "out")]), seen  # fmt: skip
    assert locks.locks_held() == before


def test_shared_entries_of_one_run_share_one_hold_and_an_exclusive_one_waits_for_them_and_they_for_it(own_job) -> None:
    """Two clones of one run in the template's section side by side, by one descriptor, the last one out letting it go;
    a build of the same run waits for both, and a clone that comes during the build waits for it (review 228's finding
    2: before, shared entries went one after the other)."""
    waited: list[str] = []

    def emit(kind: str, machine: str | None, text: str, **_: object) -> None:
        if kind == "waiting" and text and machine is not None:
            waited.append(machine)

    ctx = SimpleNamespace(job=own_job, emit=emit, cancelled=asyncio.Event())
    path = locks._folder(locks._state_of(own_job)) / TEMPLATE
    before = dict(locks.locks_held())
    inside: dict[str, int] = {}
    leave = {task: asyncio.Event() for task in "abcd"}

    async def enter(task: str, shared: bool) -> None:
        async with locks.section(ctx, TEMPLATE, shared=shared, machine=task):  # type: ignore[arg-type]
            inside[task] = len(_descriptors_of(path))
            await leave[task].wait()
            del inside[task]

    async def until(what: Callable[[], bool], said: str) -> None:
        for _ in range(250):
            if what():
                return
            await asyncio.sleep(0.02)
        pytest.fail(said)

    async def scene() -> None:
        tasks = {task: asyncio.create_task(enter(task, True)) for task in "ab"}
        await until(lambda: set(inside) == {"a", "b"}, "the two clones side by side")
        assert inside == {"a": 1, "b": 1} and waited == []
        assert not await asyncio.to_thread(_free, path)
        tasks["c"] = asyncio.create_task(enter("c", False))
        await until(lambda: waited == ["c"], "the build waiting for the clones")
        leave["a"].set()
        await tasks["a"]
        assert not await asyncio.to_thread(_free, path), "the first clone out let the other's lock go"
        await asyncio.sleep(0.1)
        assert set(inside) == {"b"}
        leave["b"].set()
        await until(lambda: set(inside) == {"c"}, "the build once the clones are out")
        tasks["d"] = asyncio.create_task(enter("d", True))
        await until(lambda: waited == ["c", "d"], "a clone waiting for the build")
        await asyncio.sleep(0.1)
        assert set(inside) == {"c"} and inside["c"] == 1
        leave["c"].set()
        await until(lambda: set(inside) == {"d"}, "the clone once the build is out")
        leave["d"].set()
        await asyncio.gather(*tasks.values())

    with _flock_of_the_process():
        asyncio.run(scene())
    assert locks.locks_held() == before and locks._ENTERED == {} and _descriptors_of(path) == []
    assert _free(path)


# How long a clone's follow waits for the other's before it is taken to follow alone.
FREE = 5


def test_a_shared_entry_waits_for_an_exclusive_one_of_its_run_still_waiting_for_another_run(own_job) -> None:
    """Another process holds the template; a build of this run waits for it, then a clone of this run comes: the clone
    never counts in beside the build still waiting, and goes in once the build is out (review 231's finding 1). And a
    task that holds a section exclusively and enters it shared waits for itself till the run's stop: each wait says
    whose entry it waits behind, another run's or this run's own."""
    said: list[tuple[str, str]] = []

    def emit(kind: str, machine: str | None, text: str, **_: object) -> None:
        if kind == "waiting" and text and machine is not None:
            said.append((machine, text))

    ctx = SimpleNamespace(job=own_job, emit=emit, cancelled=asyncio.Event())
    path = locks._folder(locks._state_of(own_job)) / TEMPLATE
    before = dict(locks.locks_held())
    seen: list[tuple[str, str]] = []

    async def enter(task: str, shared: bool) -> None:
        async with locks.section(ctx, TEMPLATE, shared=shared, machine=task):  # type: ignore[arg-type]
            seen.append((task, "in"))
            await asyncio.sleep(0.2)
            seen.append((task, "out"))

    async def until(count: int, what: str) -> None:
        for _ in range(250):
            if len(said) >= count:
                return
            await asyncio.sleep(0.02)
        pytest.fail(what)

    holder = subprocess.Popen(
        [sys.executable, "-I", "-c", HOLD, str(path), ""], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert holder.stdin is not None and holder.stdout is not None

    async def scene() -> None:
        build = asyncio.create_task(enter("build", False))
        await until(1, "the build waiting for the other process")
        clone = asyncio.create_task(enter("clone", True))
        await until(2, "the clone waiting for the build")
        await asyncio.sleep(0.1)
        assert seen == []
        holder.stdin.close()
        await asyncio.gather(build, clone)

    try:
        assert holder.stdout.readline().strip() == "held"
        asyncio.run(scene())
    finally:
        if not holder.stdin.closed:
            holder.stdin.close()
        holder.wait(30)
    assert seen == [("build", "in"), ("build", "out"), ("clone", "in"), ("clone", "out")], seen

    async def again() -> None:
        async with locks.section(ctx, TEMPLATE, machine="held"):  # type: ignore[arg-type]
            asyncio.get_running_loop().call_later(0.3, ctx.cancelled.set)
            with pytest.raises(asyncio.CancelledError):
                async with locks.section(ctx, TEMPLATE, shared=True, machine="again"):  # type: ignore[arg-type]
                    pytest.fail("a task counted a shared entry in beside its own exclusive one")

    ctx.cancelled = asyncio.Event()
    asyncio.run(again())
    assert said == [
        ("build", "waiting for another run to leave the section template-pve"),
        ("clone", "waiting for this run to leave the section template-pve"),
        ("again", "waiting for this run to leave the section template-pve"),
    ]
    assert locks.locks_held() == before and locks._ENTERED == {} and _descriptors_of(path) == []


class _Cloning:
    """A host's client for create's clone, a stand-in: the next free VMID, a clone sent onto it, and a follow of its
    task that waits until the other clone of the run follows too (at most FREE seconds), then reads, from another
    process, whether nextid is free and the template held, and the template's descriptors in this one; and at each
    clone's call, whether nextid is free: one read at a time, since a probe holds the lock it tries for a moment."""

    def __init__(self, nextid: Path, template: Path) -> None:
        self.nextid, self.template, self.free = nextid, template, 100
        self.together, self.read = threading.Barrier(2, timeout=FREE), threading.Barrier(2, timeout=FREE)
        self.probing = threading.Lock()
        self.seen: dict[int, tuple[bool, bool, int] | str] = {}
        self.sent: dict[int, bool] = {}

    def next_id(self) -> int:
        return self.free

    def clone(self, node: str, source: int, newid: int, *_: object, **__: object) -> SimpleNamespace:
        with self.probing:
            self.sent[newid] = _free(self.nextid)
        self.free = newid + 1
        return SimpleNamespace(upid=f"UPID:{node}:{newid}", vmid=newid, node=node)

    def follow(self, task: SimpleNamespace, *_: object) -> SimpleNamespace:
        try:
            self.together.wait()
        except threading.BrokenBarrierError:
            self.seen[task.vmid] = "followed alone"
            return SimpleNamespace(warnings=0)
        with self.probing:
            self.seen[task.vmid] = (_free(self.nextid), _free(self.template), len(_descriptors_of(self.template)))
        self.read.wait()
        return SimpleNamespace(warnings=0)


def test_two_clones_of_one_run_follow_side_by_side_and_another_run_finds_nextid_free_meanwhile(
    own_job, monkeypatch
) -> None:
    # Review 228's finding 2, in create's own clone: the second clone waited for the template while it held nextid,
    # so it went after the first's whole follow, and every other run's create on the host waited as long for nextid.
    folder = locks._folder(locks._state_of(own_job))
    client = _Cloning(folder / NEXTID, folder / TEMPLATE)
    values = {"proxmox_storage": SimpleNamespace(value="")}
    host = SimpleNamespace(client=client, name="pve", pool="aw-pool", values=values)
    source = SimpleNamespace(template_id=9000, node="pve")

    @contextlib.asynccontextmanager
    async def shield(*_: object) -> AsyncIterator[None]:
        yield

    async def owned(self: create.Making, task: object) -> None:
        return None

    monkeypatch.setattr(create.Making, "_own", owned)
    judged: list[tuple[bool, ...]] = []
    held = (client.nextid, client.template)
    monkeypatch.setattr(
        create, "judged_again", lambda host, source: judged.append(tuple(p.exists() and not _free(p) for p in held))
    )
    ctx = SimpleNamespace(
        job=own_job, emit=lambda *_, **__: None, cancelled=asyncio.Event(), stopping=threading.Event(), shield=shield
    )
    before = dict(locks.locks_held())
    mine = block.Claim(own_job.id)
    route = SimpleNamespace(stopped="")
    making = [
        create.Making(ctx, host, route, create.Plan(), source, name, name, mine=mine)  # type: ignore[arg-type]
        for name in ("alpha", "beta")
    ]

    async def both() -> None:
        await asyncio.gather(*(each._clone() for each in making))

    asyncio.run(both())
    assert client.seen == {100: (True, False, 1), 101: (True, False, 1)}, client.seen
    # Review 259's finding 3: each clone sent inside nextid's hold, which the last to clone holds alone.
    assert client.sent == {100: False, 101: False}, client.sent
    assert judged == [(True, True)] * 2, judged
    assert locks.locks_held() == before and locks._ENTERED == {}


def test_a_stop_the_route_kept_while_a_clone_waited_for_nextid_sends_nothing(own_job, monkeypatch) -> None:
    # Review 262's finding 2: a VM past _made's look at the stop waits for nextid while another VM's forward stops the
    # route. And finding 4: the template changed meanwhile, CHANGED's line names the --set values it leaves out.
    folder = locks._folder(locks._state_of(own_job))
    client = _Cloning(folder / NEXTID, folder / TEMPLATE)
    values = {"proxmox_storage": SimpleNamespace(value="")}
    host = SimpleNamespace(client=client, name="pve", pool="aw-pool", values=values, host_flag="")
    source = SimpleNamespace(template_id=9000, node="pve")
    waited: list[str] = []

    def emit(kind: str, machine: str | None, text: str, **_: object) -> None:
        if kind == "waiting" and text:
            waited.append(text)

    ctx = SimpleNamespace(job=own_job, emit=emit, cancelled=asyncio.Event(), stopping=threading.Event())
    route = SimpleNamespace(stopped="")
    plan = create.Plan(asked={"names": ["alpha"], "set": ["vm_cores=4"]})
    mine = block.Claim(own_job.id)
    making = create.Making(ctx, host, route, plan, source, "alpha", "alpha", mine=mine)  # type: ignore[arg-type]
    changed: list[str | None] = ["the base template's disk changed"]
    monkeypatch.setattr(create, "judged_again", lambda host, source: changed[0])
    with pytest.raises(create.Failed) as failed:
        asyncio.run(making._clone())
    assert failed.value.sentence.endswith("give them again (vm_cores)."), failed.value.sentence
    changed[0] = None

    async def scene() -> None:
        async with locks.section(ctx, NEXTID, machine="beta"):  # type: ignore[arg-type]
            cloning = asyncio.create_task(making._clone())
            for _ in range(250):
                if waited:
                    break
                await asyncio.sleep(0.02)
            assert waited, "the clone did not wait for nextid"
            route.stopped = "the host refused to forward"
        with pytest.raises(create.Failed, match="alpha: the host refused to forward"):
            await cloning

    asyncio.run(scene())
    assert client.sent == {} and client.free == 100, client.sent
    assert locks._ENTERED == {}


def test_a_stop_the_route_kept_while_a_clone_was_recorded_sends_nothing(own_job, monkeypatch) -> None:
    # Review 265's finding 7: the clone recorded, not sent, and its record taken out again. The record's write is the
    # last wait before the clone is sent (review 270's 6).
    folder = locks._folder(locks._state_of(own_job))
    client = _Cloning(folder / NEXTID, folder / TEMPLATE)
    route = SimpleNamespace(stopped="")

    def cloning(name: str, **fields: object) -> jobs.Record:
        route.stopped = "the host refused to forward"
        return recorded(name, **fields)  # type: ignore[arg-type]

    @contextlib.asynccontextmanager
    async def shield(*_: object) -> AsyncIterator[None]:
        yield

    recorded = own_job.cloning
    monkeypatch.setattr(own_job, "cloning", cloning)
    monkeypatch.setattr(create, "judged_again", lambda host, source: None)
    values = {"proxmox_storage": SimpleNamespace(value="")}
    host = SimpleNamespace(client=client, name="pve", pool="aw-pool", values=values, host_flag="")
    source = SimpleNamespace(template_id=9000, node="pve")
    ctx = SimpleNamespace(
        job=own_job, emit=lambda *_, **__: None, cancelled=asyncio.Event(), stopping=threading.Event(), shield=shield
    )
    mine = block.Claim(own_job.id)
    making = create.Making(ctx, host, route, create.Plan(), source, "alpha", "alpha", mine=mine)  # type: ignore[arg-type]
    with pytest.raises(create.Failed, match="alpha: the host refused to forward"):
        asyncio.run(making._clone())
    assert client.sent == {} and (own_job.read()["cloning"], own_job.read()["sent"]) == ({}, [])
    assert locks._ENTERED == {}


@pytest.mark.parametrize("again", [100, 101])
def test_a_clone_whose_answer_was_lost_keeps_its_name_as_sent_whatever_vmid_the_next_clone_gets(
    own_job, monkeypatch, again
) -> None:
    # Review 600's H1: the answer of the clone onto 100 lost and nothing found there, the next clone is refused (403)
    # onto the VMID nextid gives again, the same or another: the first was sent, so its name is kept in `sent`.
    folder = locks._folder(locks._state_of(own_job))

    class Lost(_Cloning):
        def __init__(self, nextid: Path, template: Path) -> None:
            super().__init__(nextid, template)
            self.ids, self.calls = [100, again], list[int]()

        def next_id(self) -> int:
            return self.ids.pop(0)

        def clone(self, node: str, source: int, newid: int, *_: object, **__: object) -> SimpleNamespace:
            self.calls.append(newid)
            if len(self.calls) == 1:
                raise Unknown("the clone's answer was lost")
            raise Denied(403, "the clone")

        def permissions(self, path: str) -> SimpleNamespace:
            return SimpleNamespace(privileges={fleet.AUDIT: True})

        def resources(self, kind: str) -> list[object]:
            return []

    client = Lost(folder / NEXTID, folder / TEMPLATE)

    @contextlib.asynccontextmanager
    async def shield(*_: object) -> AsyncIterator[None]:
        yield

    monkeypatch.setattr(create, "judged_again", lambda host, source: None)
    monkeypatch.setattr(create, "LISTING_LAG", -1.0)
    values = {"proxmox_storage": SimpleNamespace(value="")}
    host = SimpleNamespace(client=client, name="pve", pool="aw-pool", values=values, host_flag="")
    source = SimpleNamespace(template_id=9000, node="pve")
    ctx = SimpleNamespace(
        job=own_job, emit=lambda *_, **__: None, cancelled=asyncio.Event(), stopping=threading.Event(), shield=shield
    )
    route = SimpleNamespace(stopped="")
    mine = block.Claim(own_job.id)
    making = create.Making(ctx, host, route, create.Plan(), source, "alpha", "alpha", mine=mine)  # type: ignore[arg-type]
    with pytest.raises(Denied):
        asyncio.run(making._clone())
    assert client.calls == [100, again]
    assert (own_job.read()["cloning"], own_job.read()["sent"]) == ({}, ["alpha"])
    assert locks._ENTERED == {}


def test_a_short_lock_is_a_lock_file_of_its_own_in_the_locks_folder_named_from_the_target_s_real_path(
    state, tmp_path
) -> None:
    folder = tmp_path / "person"
    folder.mkdir()
    (tmp_path / "linked").symlink_to(folder)
    target = folder / "config"
    before = sorted(os.listdir(folder))
    assert not (state / paths.LOCKS).exists()
    with locks.short(state, tmp_path / "linked" / "config"):
        made = sorted((state / paths.LOCKS).iterdir())
        assert [path.name for path in made] == [f"short-{_digest(target)}"]
        assert oct(made[0].stat().st_mode & 0o777) == oct(0o600) and made[0].stat().st_size == 0
        assert not _free(made[0])
        # One target is one lock, however its path is spelled.
        assert locks._holding(locks._short_path(state, target)) is not None
        with pytest.raises(RuntimeError, match="holds the short lock"):
            with locks.short(state, target):
                pytest.fail("a thread took the short lock it holds again")
    assert sorted(os.listdir(folder)) == before, "a short lock left a file beside its target"
    assert _free(made[0]) and locks._holding(made[0]) is None
    # A link where its lock file goes is never followed.
    other = folder / "other"
    lock = state / paths.LOCKS / f"short-{_digest(other)}"
    lock.symlink_to(tmp_path / "elsewhere")
    with pytest.raises(OSError) as raised, locks.short(state, other):
        pytest.fail("a lock was taken through a link")
    assert raised.value.errno == errno.ELOOP and not (tmp_path / "elsewhere").exists()


def test_a_short_lock_asked_for_a_read_makes_nothing(tmp_path) -> None:
    """A reader's short lock makes neither the locks folder nor its file: where no write has made them, the block
    runs without it, so a reader before a refusal (init's of a home that is a link) leaves nothing written."""
    state, target = tmp_path / "state", tmp_path / "host.yml"
    with locks.short(state, target, reading=True):
        assert not state.exists()
    state.mkdir()
    with locks.short(state, target, reading=True):
        assert list(state.iterdir()) == []
    assert list(state.iterdir()) == []
    with locks.short(state, target):
        pass
    with locks.short(state, target, reading=True):
        assert locks._holding(locks._short_path(state, target)) is not None


def _digest(target: Path) -> str:
    """A short lock file's name's digest, worked out here on its own: of the target's real path."""
    return hashlib.sha256(os.path.realpath(target).encode()).hexdigest()[:32]


def test_two_writers_in_two_processes_under_one_short_lock_keep_both_changes(home, state, tmp_path) -> None:
    counter = tmp_path / "counter"
    counter.write_text("0")
    writers = [
        subprocess.Popen(
            [sys.executable, "-I", "-c", COUNTED, str(LIB), str(state), str(counter), "60"], env=environment(home)
        )
        for _ in range(2)
    ]
    assert [writer.wait(timeout=120) for writer in writers] == [0, 0]
    assert counter.read_text() == "120"


def test_two_threads_of_one_process_under_one_short_lock_keep_both_changes(state, tmp_path) -> None:
    counter = tmp_path / "counter"
    counter.write_text("0")

    def counting() -> None:
        for _ in range(60):
            with locks.short(state, counter):
                now = int(counter.read_text())
                time.sleep(0.002)
                counter.write_text(str(now + 1))

    with _flock_of_the_process():
        threads = [threading.Thread(target=counting) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(120)
    assert counter.read_text() == "120"


def _short_writes(state: Path, tmp_path: Path, own_job: jobs.Job) -> dict[str, tuple[Path, Callable[[], object]]]:
    """Each short write of the new engine, with the file whose short lock it takes."""
    where = paths.home(REPO)
    layout = fleet_hosts.Layout(where)
    host_yml = layout.hosts_dir / "pve" / fleet_hosts.HOST_FILE
    config, known = tmp_path / "ssh" / "agent-warehouse.conf", tmp_path / "ssh" / "agent-warehouse.known_hosts"

    def host() -> str:
        fields = {"address": "127.0.0.1", "api_port": 8006, "token_user": ENGINE_USER, "token_id": ENGINE_TOKEN}
        return fleet_hosts.write(layout, "pve", fleet_hosts.MISSING, change=lambda raw: raw.update(fields))

    def vault() -> int:
        with sealed._locked(where) as number:
            return number

    return {
        "a job's record": (own_job.record, lambda: own_job.update(stop={"by": "aw cancel", "at": 1.0})),
        "this computer's ID": (state / paths.COMPUTER, lambda: computer.own(state)),
        "fleet.json": (record.path(where), lambda: record.write(where, record.first(record.new_id()))),
        "the vault": (record.path(where), vault),
        "settings.yml": (
            paths.fleet_dir(where) / overrides.SETTINGS,
            lambda: overrides.set(where, "vm_cores", 4, None, overrides.MISSING),
        ),
        "client.yml": (paths.client_file(where), lambda: overrides.set_current(where, "pve", overrides.MISSING)),
        "host.yml": (host_yml, host),
        "host.yml read": (host_yml, lambda: layout.state("pve")),
        "the SSH config": (config, lambda: aliases.swap(config, None, "Host x\n", state=state)),
        "the known-hosts file": (known, lambda: hostkeys.file(known, IDENTITY, ONE, state)),
    }


SHORT_WRITES = (
    "a job's record",
    "this computer's ID",
    "fleet.json",
    "the vault",
    "settings.yml",
    "client.yml",
    "host.yml",
    "host.yml read",
    "the SSH config",
    "the known-hosts file",
)


@pytest.mark.parametrize("write", SHORT_WRITES)
def test_each_short_write_waits_while_another_process_holds_its_short_lock(
    home, state, tmp_path, own_job, write
) -> None:
    # A write of the fleet's files reads the file and writes it from what it read: a second writer between the two
    # would lose the first's change. Each takes its file's short lock (never a flock on its folder, which macOS's NFS
    # takes and keeps nothing by: X40a's c09), so it waits for a writer of another process.
    writes = _short_writes(state, tmp_path, own_job)
    if write != "fleet.json":
        record.write(paths.home(REPO), record.first(record.new_id()))
    if write == "host.yml read":
        writes["host.yml"][1]()
    target, writing = writes[write]
    holder = subprocess.Popen(
        [sys.executable, "-I", "-c", SHORT_HELD, str(LIB), str(state), str(target)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=environment(home),
    )
    done: dict[str, object] = {}

    def writer() -> None:
        try:
            done["returned"] = writing()
        except Exception as error:
            done["raised"] = error

    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
        thread = threading.Thread(target=writer, daemon=True)
        thread.start()
        thread.join(0.5)
        assert thread.is_alive() and done == {}, f"{write} went on while another process held its short lock: {done}"
        assert holder.stdin is not None
        holder.stdin.close()
        assert holder.wait(timeout=30) == 0
        thread.join(30)
        assert not thread.is_alive() and "raised" not in done, done
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=30)
        for stream in (holder.stdin, holder.stdout):
            if stream is not None and not stream.closed:
                stream.close()
    assert not [name for name in locks.locks_held().values() if name.startswith("the short lock")]
