"""A job: one run's folder, its record and its own kernel lock (lib/claude_vm/runs/job.py;
§16.8).

Each state is made by a run of a child process of the test's, as a real run is a process of its own: the job's lock is
held while that process lives and let go by the kernel when it ends, however it ends. The rules with a test of their
own: a job's state is derived from its record and that lock alone, never from a pid, a process's start or the process
table (a scan of runs/, and a record whose pid lies, of another process's job); only create writes the pid and the
start; the lock is asked before the record, so a run that ends just after its record is read reads running, never
lost; a child that outlives its killed run holds no lock; a job dropped leaves no record, unlinked while the drop holds
the folder's lock, a writer racing the drop lands its change before it or is refused, and the drop never fails on what
it cannot remove and says where the record is left; a handle read across another process's drop is no such job,
never running or lost; a change is refused as Gone only where the record is gone or is no record (a record nested past
what is read, or a directory at its name, among them), any other error of the read raised as itself; a lock that cannot
be read is an error, never a free lock, so a living run is never read as lost for a descriptor limit or a folder's
mode; and a reader never fails on a folder half removed.
"""

from __future__ import annotations

import ast
import contextlib
import errno
import json
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import harness
import pytest
from aw_kit import environment, imports_of, searched_for
from harness import REPO, repo_files
from test_aw_packages import _imported, _package

from claude_vm.fleet import paths
from claude_vm.runs import job as jobs
from claude_vm.runs import locks
from claude_vm.schema import patterns
from claude_vm.secret import MARK, Secret
from claude_vm.text import plain_text

LIB = REPO / "lib"
RUNS = LIB / "claude_vm" / "runs"
SECRET = "unit-test-aw-job-secret"

# The modules of runs/ that may import claude_vm.proc, the walk of the process table, each with why: to end a run's
# tree, never to decide a state.
PROCESS_TABLE: dict[str, str] = {
    "claude_vm/runs/attached.py": "a run's end: the tree under the run remembered at a Ctrl-C, and ended by end_under",
    "claude_vm/runs/detached.py": "a starter's end of a run not under way, and of busctl at any end of its wait: each"
    " ended by end with its tree, not its group",
    "claude_vm/runs/stop.py": "a cancel's last step: the tree of a run its Ctrl-C did not end, read before the signal,"
    " ended by end_under while the job's lock is held",
}
# What reads a process's start or the process table, in any module of runs/: ps's start column, Linux's /proc but this
# process's own cgroup (detached.py's session scope, experiment 58), a library of processes, 2.x's MCP jobs' reading
# of a start (desktop.py's PS_ENV), a pidfd.
READS_A_PROCESS = re.compile(r"lstart|/proc\b|\bpsutil\b|\bPS_ENV\b|\bpidfd")
# The one module that reads a file of /proc, and the one file: its own cgroup (§16.8's session line), never a path on.
CGROUP_READER = "claude_vm/runs/detached.py"
OWN_CGROUP = re.compile(r"/proc/self/cgroup(?![\w./-])")
NEVER_IMPORTED = ("claude_vm.mcp", "claude_vm.desktop")

# A run in a child process: it makes its job, says the job's ID (and a child's pid of its own where asked), waits for
# the test's line, then ends as asked: with an outcome, or with none.
CHILD = """
import os, subprocess, sys
sys.path.insert(0, {lib!r})
from pathlib import Path
from claude_vm.runs import job as jobs

then = sys.argv[2]
made = jobs.create(Path(sys.argv[1]), "deploy", "aw deploy alpha", "pve", ["alpha"], {{"kind": "terminal"}}, True)
said = [made.id]
if then == "sleeper":
    # A child of the run's that outlives it: started with close_fds off even, in a session of its own, so that the
    # run's death does not reach it.
    said.append(str(subprocess.Popen(["sleep", "300"], close_fds=False, start_new_session=True).pid))
if then == "next":
    print(*said, flush=True)
    sys.stdin.readline()
    for i in range(100):
        made.emit("next", "alpha", f"line {{i}}", matter=f"m{{i}}")
    sys.exit(0)
if then == "drop":
    # The drop held at its close of the job's lock until the test's next line: the record unlinked, the lock held.
    held, close, seen = made._held_here(), os.close, []
    def closing(descriptor):
        if descriptor == held and not seen:
            seen.append(descriptor)
            print("unlinked", flush=True)
            sys.stdin.readline()
        close(descriptor)
    os.close = closing
print(*said, flush=True)
sys.stdin.readline()
if then in jobs.OUTCOMES:
    made.emit("end", None, "as asked", outcome=then, exit=0 if then == "succeeded" else 1)
if then == "drop":
    jobs.drop(made)
    print("dropped", flush=True)
    sys.stdin.readline()
"""


@pytest.fixture
def jobs_dir(home: Path) -> Path:
    """The jobs folder of the test's own fleet home, as fleet/paths.py names it."""
    return paths.jobs_dir(paths.home(REPO))


@contextlib.contextmanager
def _run(jobs_dir: Path, then: str, home: Path) -> Iterator[tuple[subprocess.Popen, list[str]]]:
    """A run in a child process, which has made its job, and what it said: the job's ID, then a child's pid where
    asked. Ended whole on the way out where it still runs."""
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", CHILD.format(lib=str(LIB)), str(jobs_dir), then],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=environment(home),
        preexec_fn=harness._default_signals,
    )
    try:
        assert process.stdout is not None
        if not select.select([process.stdout], [], [], 60)[0]:
            pytest.fail("the run made no job within a minute")
        said = process.stdout.readline().split()
        if not said:
            pytest.fail(f"the run made no job: {process.communicate(timeout=30)[1]}")
        yield process, said
    finally:
        if process.poll() is None:
            harness._end(process)
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()


def _go(process: subprocess.Popen) -> int:
    """The test's line to a run, and how it ended."""
    assert process.stdin is not None
    process.stdin.write("go\n")
    process.stdin.close()
    return process.wait(timeout=60)


def _said(process: subprocess.Popen) -> str:
    """The test's line to a run that goes on, and the next line it says."""
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write("go\n")
    process.stdin.flush()
    if not select.select([process.stdout], [], [], 60)[0]:
        pytest.fail("the run said nothing within a minute")
    return process.stdout.readline().strip()


def _rewritten(job: jobs.Job, **fields: object) -> None:
    """fields written into a job's record by hand, as an outside hand would: `update` writes none of create's."""
    record = json.loads(job.record.read_text())
    job.record.write_text(json.dumps({**record, **fields}))


def _made(jobs_dir: Path, **given) -> jobs.Job:
    """A job of this process's own, for what a run does in its process."""
    words = {
        "verb": "deploy",
        "command": "aw deploy alpha",
        "host": "pve",
        "machines": ["alpha"],
        "starter": {"kind": "terminal"},
        "attached": True,
    }
    words.update(given)
    return jobs.create(jobs_dir, **words)


@pytest.fixture
def made(jobs_dir: Path) -> Iterator[jobs.Job]:
    """A job of this process's own, dropped after the test: its lock let go before the next."""
    job = _made(jobs_dir)
    yield job
    if job._held_here() is not None:
        jobs.drop(job)


def _in_a_thread(name: str, target: Callable[[], object]) -> tuple[threading.Thread, dict[str, object]]:
    """target started in a thread of its own, of that name, and what it returned or raised, once it ends."""
    ended: dict[str, object] = {}

    def run() -> None:
        try:
            ended["returned"] = target()
        except Exception as error:
            ended["raised"] = error

    thread = threading.Thread(target=run, name=name, daemon=True)
    thread.start()
    return thread, ended


def _folder(job: jobs.Job) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(job.folder.iterdir())}


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def _free(lock: Path) -> bool:
    """Whether an exclusive lock on the file is free, asked from a process of its own."""
    script = (
        "import fcntl, os, sys\n"
        "held = os.open(sys.argv[1], os.O_RDWR)\n"
        "try:\n    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)\nexcept BlockingIOError:\n    sys.exit(3)\n"
    )
    found = subprocess.run([sys.executable, "-I", "-c", script, str(lock)], timeout=60, check=False)
    assert found.returncode in (0, 3), found
    return found.returncode == 0


# ---------------------------------------------------------------- the folder and the record ----


def test_a_clone_is_recorded_before_it_is_sent_and_its_upid_once_it_answers(jobs_dir, made) -> None:
    """Card G24: a deploy's clone is found after its run is lost by what its job's record says (§16.4): the VMID and
    its node before the call is sent, the UPID beside them once it answers, the time of the first write kept for the
    same VMID, a new VMID written over it; each VM by its name, beside the others; a value of no clone's form refused,
    nothing written. Only the run that made the job writes it: test_only_the_run_that_made_a_job_emits_listens_or_drops.
    """
    made.cloning("delta", vmid=9001, node="pve", source=9000)
    first = made.read()["cloning"]["delta"]
    assert {key: first[key] for key in ("vmid", "node", "source", "upid")} == {
        "vmid": 9001,
        "node": "pve",
        "source": 9000,
        "upid": "",
    }
    upid = "UPID:pve:00001000:00002000:6740A1B2:qmclone:9000:aw@pve!engine:"
    made.cloning("delta", vmid=9001, node="pve", source=9000, upid=upid)
    assert made.read()["cloning"]["delta"] == {**first, "upid": upid}
    made.cloning("echo", vmid=9002, node="pve", source=9000)
    made.cloning("delta", vmid=9003, node="pve", source=9000)
    found = made.read()["cloning"]
    assert sorted(found) == ["delta", "echo"] and (found["delta"]["vmid"], found["delta"]["upid"]) == (9003, "")
    assert found["delta"]["at"] >= first["at"]
    before = made.read()
    for name, vmid, node, source, given in (
        ("", 9001, "pve", 9000, ""),
        ("delta", 99, "pve", 9000, ""),
        ("delta", True, "pve", 9000, ""),
        ("delta", 9001, "", 9000, ""),
        ("delta", 9001, "pve", 99, ""),
        ("delta", 9001, "pve", "9000", ""),
        ("delta", 9001, "pve", 9000, "line\nbreak"),
    ):
        with pytest.raises(ValueError):
            made.cloning(name, vmid=vmid, node=node, source=source, upid=given)
    assert made.read() == before
    # Only cloning() writes the field, with its checks: never update.
    for field, value in (("cloning", {"delta": {"vmid": "no"}}), ("sent", ["delta"])):
        with pytest.raises(ValueError, match="by Job.cloning or Job.uncloned alone"):
            made.update(**{field: value})
    assert made.read() == before


def test_a_clone_proxmox_refused_is_taken_out_of_the_record_where_it_names_that_vmid(jobs_dir, made) -> None:
    made.cloning("delta", vmid=9001, node="pve", source=9000)
    made.cloning("echo", vmid=9002, node="pve", source=9000)
    made.uncloned("delta", 9005)
    assert sorted(made.read()["cloning"]) == ["delta", "echo"]
    made.uncloned("delta", 9001)
    made.uncloned("nothing", 9001)
    assert list(made.read()["cloning"]) == ["echo"] and made.read()["cloning"]["echo"]["vmid"] == 9002
    assert made.read()["sent"] == []
    # Review 598's H1: a clone sent is kept by its name whatever its end, seen (sent) or replaced unseen (the next
    # one refused), once each.
    made.uncloned("echo", 9002, sent=True)
    made.cloning("foxtrot", vmid=9003, node="pve", source=9000)
    made.cloning("foxtrot", vmid=9003, node="pve", source=9000, upid="UPID:pve:1")
    assert made.read()["sent"] == ["echo"]
    made.cloning("foxtrot", vmid=9004, node="pve", source=9000)
    made.uncloned("foxtrot", 9004)
    assert (made.read()["cloning"], made.read()["sent"]) == ({}, ["echo", "foxtrot"])


def test_a_job_is_a_folder_of_its_own_its_files_kept_to_the_owner(jobs_dir, made) -> None:
    assert jobs.find(jobs_dir, made.id) is not None and patterns.full("job_id", made.id)
    assert made.folder == jobs_dir / made.id
    # The state folder and the jobs folder made with it, where there were none.
    assert [_mode(folder) for folder in (jobs_dir.parent, jobs_dir, made.folder)] == [0o700] * 3
    assert sorted(path.name for path in made.folder.iterdir()) == ["job.json", "lock"]
    assert [_mode(made.folder / name) for name in ("job.json", "lock")] == [0o600, 0o600]
    # Its lock is held, by a descriptor no child inherits.
    held = made._held_here()
    assert held is not None and not os.get_inheritable(held)
    assert not _free(made.lock)


def test_the_record_holds_what_the_run_is(jobs_dir) -> None:
    before = time.time()
    job = _made(
        jobs_dir,
        command="aw deploy alpha --set vm_cores=4",
        machines=["alpha", "beta"],
        starter={"kind": "mcp", "server": "0f1e2d3c"},
        attached=False,
        inputs={"vm_cores": 4, "names": ["alpha", "beta"]},
    )
    try:
        record = json.loads(job.record.read_text())
        assert list(record) == [
            name for name in jobs.FIELDS if name not in ("unlogged", "outcome", "exit", "ended", "why")
        ]
        assert record == {
            "id": job.id,
            "verb": "deploy",
            "command": "aw deploy alpha --set vm_cores=4",
            "inputs": {"vm_cores": 4, "names": ["alpha", "beta"]},
            "starter": {"kind": "mcp", "server": "0f1e2d3c"},
            "host": "pve",
            "machines": ["alpha", "beta"],
            "making": {},
            "names": {},
            "locks": [],
            "attached": False,
            "pid": os.getpid(),
            "started": record["started"],
            "stop": None,
            "directory": None,
            "log": None,
            "waiting": None,
            "cloning": {},
            "sent": [],
            "next": [],
            "machine_outcomes": {},
        }
        assert before <= record["started"] <= time.time()
        # What later cards write: the locks held, the run's directory and log, a stop. No time a run ends by: a
        # detached run's limit counts time awake, which no clock of the record's says (C58, X61's night leg).
        stop = {"by": "cancel", "at": 9.5}
        job.update(locks=["fleet", "machine-pve@alpha"], directory=jobs_dir / "x", log=Path("/l/run.log"), stop=stop)
        assert {name: job.read()[name] for name in ("locks", "directory", "log", "stop")} == {
            "locks": ["fleet", "machine-pve@alpha"],
            "directory": str(jobs_dir / "x"),
            "log": "/l/run.log",
            "stop": stop,
        }
        assert "deadline" not in jobs.FIELDS and "deadline" not in job.read()
        with pytest.raises(ValueError, match="no field"):
            job.update(outcomes="x")
        # The pid is what cancel signals while the job's lock is held: only create writes it, and the start with it.
        for field in jobs.CREATED:
            with pytest.raises(ValueError, match="create alone"):
                job.update(**{field: 1})
        assert (record["id"], record["pid"], record["started"]) == tuple(job.read()[n] for n in jobs.CREATED)
    finally:
        jobs.drop(job)


@pytest.mark.parametrize(
    ("given", "error"),
    [
        ({"starter": {"kind": "mcp"}}, ValueError),
        ({"starter": {"kind": "terminal", "server": "0f1e"}}, ValueError),
        ({"starter": {"kind": "cron"}}, ValueError),
        ({"starter": {"kind": "mcp", "server": "a\nb"}}, ValueError),
        ({"verb": ""}, ValueError),
        ({"machines": "alpha"}, TypeError),
        ({"attached": "yes"}, TypeError),
        ({"inputs": {"token": Secret(SECRET)}}, TypeError),
        ({"command": Secret(SECRET)}, TypeError),
        ({"inputs": {"when": object()}}, TypeError),
    ],
)
def test_a_job_is_refused_before_anything_is_made(jobs_dir, given, error) -> None:
    with pytest.raises(error):
        _made(jobs_dir, **given)
    assert not jobs_dir.exists()


def test_two_writers_of_one_record_lose_neither_change(jobs_dir, home) -> None:
    # The run's events and another process's writes (a cancel recording its stop) at once, each read, changed and
    # replaced whole: unlocked, one would replace the other's with what it read before.
    writer = (
        "import sys\n"
        f"sys.path.insert(0, {str(LIB)!r})\n"
        "from claude_vm.runs import job as jobs\n"
        "found = jobs.find(sys.argv[1], sys.argv[2])\n"
        "sys.stdin.readline()\n"
        "for i in range(100):\n    found.update(stop={'by': 'cancel', 'at': i})\n"
    )
    with _run(jobs_dir, "next", home) as (run, (job_id,)):
        other = subprocess.Popen(
            [sys.executable, "-I", "-c", writer, str(jobs_dir), job_id],
            stdin=subprocess.PIPE,
            text=True,
            env=environment(home),
        )
        try:
            assert other.stdin is not None
            other.stdin.write("go\n")
            other.stdin.close()
            assert _go(run) == 0 and other.wait(timeout=120) == 0
        finally:
            if other.poll() is None:
                harness._end(other)
    record = jobs.find(jobs_dir, job_id).read()
    assert record["stop"] == {"by": "cancel", "at": 99}
    assert record["next"] == [{"machine": "alpha", "matter": f"m{i}", "line": f"line {i}"} for i in range(100)]


# ---------------------------------------------------------------- the states ----


def test_a_living_run_reads_running_and_cancelling_once_a_stop_is_recorded(jobs_dir, home) -> None:
    with _run(jobs_dir, "cancelled", home) as (run, (job_id,)):
        found = jobs.find(jobs_dir, job_id)
        assert jobs.state(found) == "running"
        found.update(stop={"by": "cancel", "at": time.time()})
        assert jobs.state(found) == "cancelling"
        assert _go(run) == 0
    assert jobs.state(found) == "cancelled"


@pytest.mark.parametrize(("then", "read"), [(o, o) for o in jobs.OUTCOMES] + [("exit", "lost")])
def test_an_ended_run_reads_its_outcome_and_one_with_none_is_lost(jobs_dir, home, then, read) -> None:
    with _run(jobs_dir, then, home) as (run, (job_id,)):
        assert _go(run) == 0
    found = jobs.find(jobs_dir, job_id)
    assert jobs.state(found) == read and _free(found.lock)
    if then == "exit":
        assert "outcome" not in found.read()


def test_a_run_killed_outright_reads_lost_with_nothing_written_after_it_died(jobs_dir, home) -> None:
    with _run(jobs_dir, "succeeded", home) as (run, (job_id,)):
        found = jobs.find(jobs_dir, job_id)
        assert jobs.state(found) == "running"
        before = _folder(found)
        # While the run waits on its stdin: nothing forks.
        os.kill(run.pid, signal.SIGKILL)
        assert run.wait(timeout=60) == -signal.SIGKILL
    assert jobs.state(found) == "lost" and _folder(found) == before and _free(found.lock)


def test_a_run_that_ends_just_after_its_record_is_read_reads_running_never_lost(jobs_dir, home, monkeypatch) -> None:
    # state asks the lock before it reads the record: a run writes its outcome before it ends, so a lock found free
    # means any outcome is in the record read after it. Asked the other way round, a run that writes its outcome and
    # exits just after its record was read meets a free lock and no outcome, and reads lost.
    with _run(jobs_dir, "succeeded", home) as (run, (job_id,)):
        found = jobs.find(jobs_dir, job_id)
        load = jobs.Job._load

        def read_then_let_it_end(job: jobs.Job) -> dict:
            record = load(job)
            if run.poll() is None:
                # The run writes `succeeded` and exits: from here its lock is free.
                assert _go(run) == 0
            return record

        monkeypatch.setattr(jobs.Job, "_load", read_then_let_it_end)
        assert jobs.state(found) == "running" and run.poll() == 0
    assert jobs.state(found) == "succeeded"


def test_a_child_that_outlives_its_killed_run_holds_no_lock(jobs_dir, home) -> None:
    # Started as Python starts any child, close_fds off even: the job's descriptor is not inheritable, so the kernel
    # lets the lock go with the run, while the child still sleeps.
    with _run(jobs_dir, "sleeper", home) as (run, (job_id, sleeper)):
        try:
            os.kill(run.pid, signal.SIGKILL)
            run.wait(timeout=60)
            os.kill(int(sleeper), 0)  # still there
            found = jobs.find(jobs_dir, job_id)
            assert jobs.state(found) == "lost" and _free(found.lock)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(sleeper), signal.SIGKILL)


def test_the_pid_in_the_record_never_decides_a_state(jobs_dir, home) -> None:
    # A record naming a living process (this one) whose lock is free is lost; one naming a process long gone whose
    # lock is held runs. Both are another process's jobs, so that each state is asked of the lock by a probe; the record
    # is rewritten by hand, as update writes no pid.
    with _run(jobs_dir, "exit", home) as (run, (job_id,)):
        assert _go(run) == 0
    found = jobs.find(jobs_dir, job_id)
    _rewritten(found, pid=os.getpid(), started=time.time())
    assert jobs.state(found) == "lost"
    gone = subprocess.Popen(["true"])
    gone.wait()
    with _run(jobs_dir, "succeeded", home) as (run, (job_id,)):
        living = jobs.find(jobs_dir, job_id)
        _rewritten(living, pid=gone.pid, started=0)
        assert living._held_here() is None and jobs.state(living) == "running"
        assert _go(run) == 0
    assert jobs.state(living) == "succeeded" and living.read()["pid"] == gone.pid


def test_a_run_s_own_job_is_read_from_the_lock_it_holds_and_its_lock_file_never_opened_again(made, monkeypatch) -> None:
    # The run's own job is read from the descriptor it holds, never by a probe of its lock: on macOS's NFS a second
    # descriptor of the lock file is granted the lock, and its close lets the run's lock go (experiment 40's macOS half,
    # X40a: c19, c06). So no question of the process's own job opens the file, whatever handle asks it.
    opened: list[str] = []
    open_ = os.open

    def counting(path, *given, **named):
        if os.path.realpath(os.fspath(path)) == os.path.realpath(made.lock):
            opened.append(os.fspath(path))
        return open_(path, *given, **named)

    monkeypatch.setattr(os, "open", counting)
    found = jobs.find(made.folder.parent, made.id)
    assert found is not None
    assert jobs.lock_held(made) and jobs.lock_held(found)
    assert jobs.state(made) == "running" and jobs.state(found) == "running"
    assert [job.id for job in jobs.listed(made.folder.parent)] == [made.id]
    monkeypatch.undo()
    assert opened == [] and not _free(made.lock)


def test_only_the_run_that_made_a_job_emits_listens_or_drops(jobs_dir, home) -> None:
    with _run(jobs_dir, "succeeded", home) as (run, (job_id,)):
        found = jobs.find(jobs_dir, job_id)
        before = _folder(found)
        for act in (
            lambda: found.emit("report", "alpha", "x"),
            lambda: found.listen(print),
            lambda: found.cloning("alpha", vmid=9001, node="pve", source=9000),
            lambda: found.uncloned("alpha", 9001),
        ):
            with pytest.raises(RuntimeError, match="not this process's"):
                act()
        with pytest.raises(
            RuntimeError, match="held by no lock of this process's: dropped already, or made by another"
        ):
            jobs.drop(found)
        assert _folder(found) == before and jobs.state(found) == "running"
        assert _go(run) == 0


# ---------------------------------------------------------------- events ----


def test_a_listener_hears_each_event_in_order_and_the_record_keeps_what_an_agent_reads(made) -> None:
    heard: list[tuple[str, jobs.Event]] = []
    made.listen(lambda event: heard.append(("view", event)))
    made.listen(lambda event: heard.append(("log", event)))
    made.emit("stage", "alpha", "provision")
    made.emit("step", "alpha", "clone the template")
    made.emit("waiting", "alpha", "Approve the sign-in in your browser", page="https://claude.ai/oauth/authorize")
    waiting = made.read()["waiting"]
    assert waiting == {
        "page": "https://claude.ai/oauth/authorize",
        "machine": "alpha",
        "text": "Approve the sign-in in your browser",
        "since": waiting["since"],
    }
    made.emit("next", "alpha", "aw login alpha --only claude", matter="claude")
    made.emit("stage", "alpha", "configure")
    made.emit("waiting", "alpha", "")
    assert made.read()["waiting"] is None
    made.emit("next", "alpha", "aw login alpha --only github", matter="github")
    made.emit("next", "alpha", "aw login alpha", matter="claude")
    assert [step["line"] for step in made.read()["next"]] == [
        "aw login alpha",
        "aw login alpha --only github",
    ]
    made.emit("next", "alpha", "", matter="claude")
    made.emit("end", "alpha", "configured", outcome="succeeded")
    made.emit("end", "beta", "the clone failed", outcome="failed", stage="provision")
    made.emit("report", None, "alpha is ready")
    made.emit("end", None, "one machine failed", outcome="failed", exit=1)
    kinds = ["stage", "step", "waiting", "next", "stage", "waiting", "next", "next", "next", "end", "end"]
    kinds += ["report", "end"]
    assert [event.kind for who, event in heard if who == "view"] == kinds
    # Each event to each listener, in the order they registered.
    assert [who for who, _ in heard] == ["view", "log"] * len(kinds)
    assert [a[1] for a in heard[::2]] == [b[1] for b in heard[1::2]]
    record = made.read()
    assert record["waiting"] is None
    assert record["next"] == [{"machine": "alpha", "matter": "github", "line": "aw login alpha --only github"}]
    assert record["machine_outcomes"] == {
        "alpha": {"outcome": "succeeded", "stage": "configure", "why": "configured"},
        "beta": {"outcome": "failed", "stage": "provision", "why": "the clone failed"},
    }
    assert {name: record[name] for name in ("outcome", "exit", "why")} == {
        "outcome": "failed",
        "exit": 1,
        "why": "one machine failed",
    }
    assert heard[-1][1].time <= record["ended"] <= time.time()


def test_each_listener_hears_an_event_before_the_record_keeps_it_even_one_that_raises(made) -> None:
    """The record keeps an event once every listener has heard it, a listener that raised among them: a reader that
    finds a wait in the record finds its line in the text log already, so the offset an agent's call returns at a
    deploy's wait is past the wait's own line, and the next `job(id, since)` never says the wait again (I3a: macOS's
    runner read the record between its write and the log's)."""
    seen: list[object] = []

    def reading(event: jobs.Event) -> None:
        seen.append(made.read()["waiting"])

    def raising(event: jobs.Event) -> None:
        raise RuntimeError("a view whose terminal has gone")

    made.listen(reading)
    made.listen(raising)
    with pytest.raises(RuntimeError, match="terminal has gone"):
        made.emit("waiting", "alpha", "Approve this machine", page="tailscale")
    waiting = made.read()["waiting"]
    assert seen == [None] and waiting == {
        "page": "tailscale",
        "machine": "alpha",
        "text": "Approve this machine",
        "since": waiting["since"],
    }
    with pytest.raises(RuntimeError, match="terminal has gone"):
        made.emit("waiting", "alpha", "")
    assert seen == [None, waiting] and made.read()["waiting"] is None


class _CutAfterTheLast(list):
    """The job's listeners, iterated as a list is, then a KeyboardInterrupt where the loop over them turns past the
    last: the ladder's Abandoned, which a second Ctrl-C raises from its handler wherever the run's thread is."""

    def __iter__(self) -> Iterator[jobs.Listener]:
        yield from super().__iter__()
        raise KeyboardInterrupt


def test_an_end_at_once_between_the_listeners_and_the_record_still_leaves_the_event_in_the_record(
    made, monkeypatch
) -> None:
    """An end at once raised once every listener has heard an event, before the record keeps it, still lets the record
    keep it, and the run remembers the end it keeps: the end the listeners heard is the record's own, and the run's end
    at once gives the machine no second (I3a: CI's ubuntu 3.14 lost a VM's end from the record under a second Ctrl-C,
    test_aw_create.py's test_an_end_at_once_at_the_agent_s_wait_still_ends_the_vm_stopped)."""
    heard: list[str] = []
    made.emit("stage", "alpha", "provision")
    monkeypatch.setattr(made, "_listeners", _CutAfterTheLast([lambda event: heard.append(event.text)]))
    with pytest.raises(KeyboardInterrupt):
        made.emit("end", "alpha", "stopped", outcome="cancelled")
    assert heard == ["stopped"]
    assert made.read()["machine_outcomes"] == {
        "alpha": {"outcome": "cancelled", "stage": "provision", "why": "stopped"}
    }
    assert made.unended() == []


def test_an_end_at_once_inside_the_record_s_write_leaves_the_machine_unended_for_the_run_s_end(
    made, monkeypatch
) -> None:
    """An end at once raised while the record is written, which then keeps nothing of the event, leaves the run
    remembering nothing of it either: the machine is still unended, so the run's end at once ends it in the record
    (runs/attached.py's `_end`), and the record loses no machine's end (I3a)."""
    made.emit("stage", "alpha", "provision")
    written = jobs.store.replace

    def cut(*args, **kwargs) -> None:
        monkeypatch.setattr(jobs.store, "replace", written)
        raise KeyboardInterrupt

    monkeypatch.setattr(jobs.store, "replace", cut)
    with pytest.raises(KeyboardInterrupt):
        made.emit("end", "alpha", "stopped", outcome="cancelled")
    assert made.read()["machine_outcomes"] == {}
    assert made.unended() == ["alpha"]
    made.emit("end", "alpha", "stopped at once", outcome="cancelled")
    assert made.read()["machine_outcomes"] == {
        "alpha": {"outcome": "cancelled", "stage": "provision", "why": "stopped at once"}
    }
    assert made.unended() == []


@pytest.mark.parametrize("raised", [RuntimeError("a view's error"), KeyboardInterrupt()], ids=["error", "Abandoned"])
def test_a_listener_s_error_is_raised_from_the_record_s_own_where_the_record_s_write_fails_too(
    made, monkeypatch, raised
) -> None:
    """A listener's error, the view's held second Ctrl-C (the ladder's Abandoned) among them, is the one emit raises
    where the record's write then fails as well, the write's error its cause: neither is lost (I3a, review 144's
    finding 1)."""

    def raising(event: jobs.Event) -> None:
        raise raised

    def full(*args, **kwargs) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    made.emit("stage", "alpha", "provision")
    made.listen(raising)
    monkeypatch.setattr(jobs.store, "replace", full)
    with pytest.raises(type(raised)) as caught:
        made.emit("end", "alpha", "stopped", outcome="cancelled")
    assert caught.value is raised
    assert isinstance(caught.value.__cause__, OSError) and caught.value.__cause__.errno == errno.ENOSPC


def test_an_end_at_once_just_after_the_record_s_write_gives_the_machine_no_second_end(made, monkeypatch) -> None:
    """An end at once raised once the record has kept a machine's end, before the run remembers it, leaves the machine
    out of what the run's end at once ends: the record already holds its end, which a second (runs/attached.py's
    UNENDED) would replace, so `aw job`, `logs` and an agent would read `cancelled` for a machine whose own end said
    otherwise (I3a, review 144's finding 2)."""
    made.emit("stage", "alpha", "provision")
    written = jobs.store.replace

    def cut(*args, **kwargs) -> None:
        written(*args, **kwargs)
        monkeypatch.setattr(jobs.store, "replace", written)
        raise KeyboardInterrupt

    monkeypatch.setattr(jobs.store, "replace", cut)
    with pytest.raises(KeyboardInterrupt):
        made.emit("end", "alpha", "deleted", outcome="succeeded")
    assert made.read()["machine_outcomes"] == {
        "alpha": {"outcome": "succeeded", "stage": "provision", "why": "deleted"}
    }
    assert made.unended() == []


def test_a_machine_that_begins_a_stage_after_its_end_is_unended_until_it_ends_again(made) -> None:
    """A whole deploy's VM ends its provision, then begins configure: that end is taken back, from the run and the
    record, so a cut in configure gets the VM an end of its own that agrees with the run's exit (LOWS 83b-1)."""
    made.emit("stage", "alpha", "provision")
    made.emit("stage", "alpha", "provision", outcome="done")
    made.emit("end", "alpha", "provisioned", outcome="succeeded")
    assert made.unended() == [] and "alpha" in made.read()["machine_outcomes"]
    made.emit("stage", "alpha", "configure")
    assert made.unended() == ["alpha"] and made.read()["machine_outcomes"] == {}
    made.emit("end", "alpha", "stopped", outcome="cancelled")
    assert made.read()["machine_outcomes"] == {
        "alpha": {"outcome": "cancelled", "stage": "configure", "why": "stopped"}
    }
    assert made.unended() == []


def test_a_string_with_escape_sequences_is_plain_in_the_record_and_to_a_listener(jobs_dir) -> None:
    job = _made(jobs_dir, command="aw deploy \x1b[31malpha\x1b[0m")
    try:
        heard = []
        job.listen(heard.append)
        # A clipboard write (OSC 52), a title, colours, a NUL: what a machine could print into a sign-in's page.
        job.emit(
            "waiting",
            "al\x1b]0;x\x07pha",
            "\x1b]52;c;aGk=\x07Open \x1b[31mhttps://claude.ai/x\x1b[0m\x00 in your browser",
            page="https://claude.ai/x\x1b]2;title\x07",
        )
        job.emit("next", "alpha", "\x1b[1mrun\x1b[0m aw login alpha", matter="claude\x07")
        record = job.read()
        assert record["command"] == "aw deploy alpha"
        assert {name: record["waiting"][name] for name in ("machine", "text", "page")} == {
            "machine": "alpha",
            "text": "Open https://claude.ai/x in your browser",
            "page": "https://claude.ai/x",
        }
        assert record["next"] == [{"machine": "alpha", "matter": "claude", "line": "run aw login alpha"}]
        assert heard[0].text == "Open https://claude.ai/x in your browser" and heard[0].machine == "alpha"
        assert "\x1b" not in job.record.read_text() and "\\u001b" not in job.record.read_text()
    finally:
        jobs.drop(job)


@pytest.mark.parametrize(
    "event",
    [
        ("waiting", "alpha", Secret(SECRET)),
        ("report", Secret(SECRET), "x"),
        ("report", "alpha", "x", {"token": Secret(SECRET)}),
        ("next", "alpha", "x", {"matter": "claude", "with": [{"deep": Secret(SECRET)}]}),
        ("end", None, "x", {"outcome": "failed", "exit": 1, "key": Secret(SECRET)}),
    ],
)
def test_a_secret_given_to_emit_raises_and_nothing_is_written_or_heard(made, event) -> None:
    heard = []
    made.listen(heard.append)
    before = _folder(made)
    kind, machine, text, *data = event
    with pytest.raises(TypeError, match="Secret"):
        made.emit(kind, machine, text, **(data[0] if data else {}))
    with pytest.raises(TypeError, match="Secret"):
        made.update(inputs={"token": Secret(SECRET)})
    assert heard == [] and _folder(made) == before
    assert searched_for([SECRET], made.folder) == []


# A secret the run opened, and one that holds it: the longer is struck whole.
OPENED = "opened-secret-4f1c"


def test_each_secret_of_the_redaction_list_is_struck_from_an_event_before_the_record_or_a_listener_has_it(made) -> None:
    heard = []
    made.listen(heard.append)
    longer = Secret(f"{OPENED}-and-more")
    made.redact(Secret(OPENED), longer, longer)
    assert len(made.redacted) == 2
    made.emit("waiting", "alpha", f"the token is {OPENED}-and-more", section="claude")
    made.emit("report", "alpha", "x", said={OPENED: [f"in {OPENED} a list"]})
    # Split by a control character, which plain text takes out: struck after it too.
    made.emit("next", "alpha", "x", matter="claude", line=f"run {OPENED[:5]}\x01{OPENED[5:]}")
    made.emit("end", None, f"ended {OPENED}", outcome="failed", exit=1, why=OPENED)
    assert all(OPENED not in json.dumps([event.text, event.data]) for event in heard), heard
    assert heard[0].text == f"the token is {MARK}" and heard[1].data == {"said": {MARK: [f"in {MARK} a list"]}}
    assert heard[2].data["line"] == f"run {MARK}"
    assert searched_for([OPENED], made.folder) == []


@pytest.mark.parametrize("given", [[OPENED], [Secret(OPENED), OPENED.encode()], [None]])
def test_the_redaction_list_holds_secrets_alone(made, given) -> None:
    with pytest.raises(TypeError, match="Secrets alone"):
        made.redact(*given)
    assert made.redacted == ()


@pytest.mark.parametrize(
    ("kind", "machine", "data", "said"),
    [
        ("progress", "alpha", {}, "no kind of event"),
        # A child the run started is its registry's, never an event (runs/children.py).
        ("child", "alpha", {}, "no kind of event"),
        ("end", "alpha", {}, "outcome"),
        ("end", "alpha", {"outcome": "lost"}, "outcome"),
        ("end", None, {"outcome": "failed"}, "exit status"),
        ("end", None, {"outcome": "failed", "exit": True}, "exit status"),
        ("next", "alpha", {}, "matter"),
    ],
)
def test_an_event_that_is_not_one_is_refused_before_anything_is_written_or_heard(made, kind, machine, data, said):
    heard = []
    made.listen(heard.append)
    before = _folder(made)
    with pytest.raises(ValueError, match=said):
        made.emit(kind, machine, "x", **data)
    assert heard == [] and _folder(made) == before


# ---------------------------------------------------------------- reading and dropping ----


def test_listed_is_newest_first_and_find_takes_only_sixteen_hex_digits(jobs_dir) -> None:
    made = [_made(jobs_dir) for _ in range(3)]
    try:
        for when, job in zip((20.0, 30.0, 10.0), made, strict=True):
            _rewritten(job, started=when)
        assert [job.id for job in jobs.listed(jobs_dir)] == [made[1].id, made[0].id, made[2].id]
        one = made[0].id
        for asked in (one.upper(), one[:15], one + "0", "../" + one[3:], "0123456789abcdeg", "", None, 7):
            assert jobs.find(jobs_dir, asked) is None, asked
        assert jobs.find(jobs_dir, "0123456789abcdef") is None
        assert jobs.listed(jobs_dir / "none") == []
    finally:
        for job in made:
            jobs.drop(job)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads what a folder's mode forbids")
def test_find_says_a_job_folder_it_cannot_read_as_that_error_never_as_no_such_job(jobs_dir, made) -> None:
    # Python 3.14's Path.is_file() takes every error for no file, where 3.12 and 3.13 raised it: a job whose folder's
    # mode forbids the look is that error on every version, never "no such job" or "starting or ending"
    # (review/code/C23.md 7). What is not there is still none: no such file, and a folder that is no directory.
    made.folder.chmod(0)
    try:
        with pytest.raises(PermissionError):
            jobs.find(jobs_dir, made.id)
        # A listing still passes over it: a reader is never refused.
        assert jobs.listed(jobs_dir) == []
    finally:
        made.folder.chmod(0o700)
    found = jobs.find(jobs_dir, made.id)
    assert found is not None and found.folder == made.folder
    assert jobs.find(jobs_dir, "0123456789abcdef") is None
    assert jobs.find(made.record, made.id) is None


def test_drop_removes_the_record_then_closes_the_lock_then_the_folder(jobs_dir, made, monkeypatch) -> None:
    # Removing the folder while the lock file is still open makes NFS rename that file .nfsXXXX, and the folder stays
    # (experiment 40, item 3).
    held, seen = made._held_here(), []
    close = os.close

    def closing(descriptor: int) -> None:
        # The lock's close alone: its number is free afterwards, and the removal's own descriptors may take it.
        if descriptor == held and not seen:
            seen.append((made.record.exists(), made.lock.exists(), made.folder.exists()))
        close(descriptor)

    monkeypatch.setattr(jobs.os, "close", closing)
    assert jobs.drop(made) is None
    assert seen == [(False, True, True)]
    assert not made.folder.exists() and list(jobs_dir.iterdir()) == []
    assert made._held_here() is None


def test_a_drop_unlinks_the_record_while_it_holds_the_record_s_short_lock(made, monkeypatch) -> None:
    # The lock every writer takes (the record's short lock) is held across the unlink, not only asked before it: a
    # writer that read the record between the two would land a job.json again in a folder being removed.
    unlink, at_unlink = Path.unlink, []
    short = locks._short_path(made.folder.parent.parent, made.record)

    def unlinking(path: Path, *given, **named) -> None:
        if path == made.record:
            at_unlink.append("held" if not _free(short) and locks._holding(short) else "free")
        unlink(path, *given, **named)

    monkeypatch.setattr(Path, "unlink", unlinking)
    assert jobs.drop(made) is None
    assert at_unlink == ["held"] and not made.folder.exists()


def test_a_drop_waits_for_a_writer_that_holds_the_record_and_leaves_no_job_json(jobs_dir, made, monkeypatch) -> None:
    # A cancel recording its stop on a job it found a moment before, as the run that made it is refused and drops it.
    # The writer holds the record's lock: the drop's unlink waits for its change to land, then removes it, and nothing
    # is left. Unlocked, the drop would take the folder from under the writer.
    found = jobs.find(jobs_dir, made.id)
    has_read, drop_waits = threading.Event(), threading.Event()
    load, short = jobs.Job._load, locks.short

    def read_and_hold(job: jobs.Job) -> dict:
        record = load(job)
        if threading.current_thread().name == "writer":
            has_read.set()
            assert drop_waits.wait(30), "the drop never asked the record's lock"
        return record

    def short_asked(state: Path, target: Path) -> contextlib.AbstractContextManager[None]:
        if threading.current_thread().name == "dropper":
            drop_waits.set()
        return short(state, target)

    monkeypatch.setattr(jobs.Job, "_load", read_and_hold)
    monkeypatch.setattr(locks, "short", short_asked)
    writer, wrote = _in_a_thread("writer", lambda: found.update(stop={"by": "cancel", "at": 1.0}))
    assert has_read.wait(30), "the writer never read the record"
    dropper, dropped = _in_a_thread("dropper", lambda: jobs.drop(made))
    for thread in (writer, dropper):
        thread.join(60)
        assert not thread.is_alive()
    assert "raised" not in wrote and "raised" not in dropped, (wrote, dropped)
    assert wrote["returned"]["stop"] == {"by": "cancel", "at": 1.0}
    assert not made.folder.exists() and made._held_here() is None


def test_a_writer_after_the_drop_is_refused_and_lands_no_job_json(jobs_dir, made, monkeypatch) -> None:
    # The same writer, coming between the drop's unlink and its removal of the folder: refused, with nothing written
    # into the folder, where it would land a record with nothing of the job's in it. After the drop, refused the same.
    found = jobs.find(jobs_dir, made.id)
    held, left = made._held_here(), []
    close = os.close

    def closing(descriptor: int) -> None:
        # The lock's close: the record is unlinked, the folder not yet removed.
        if descriptor == held and not left:
            with pytest.raises(jobs.Gone, match="no record"):
                found.update(stop={"by": "cancel", "at": 1.0})
            left.append(sorted(path.name for path in made.folder.iterdir()))
        close(descriptor)

    monkeypatch.setattr(jobs.os, "close", closing)
    jobs.drop(made)
    assert left == [["lock"]] and not made.folder.exists()
    with pytest.raises(jobs.Gone, match="dropped"):
        found.update(stop={"by": "cancel", "at": 2.0})
    assert not made.folder.exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root removes what a folder's mode forbids")
def test_a_drop_never_fails_on_what_it_cannot_remove(jobs_dir, made) -> None:
    # A refused run drops its job before its refusal is said: what the drop cannot remove (on NFS, the lock file
    # another process has open, renamed .nfsXXXX) is left as it is, and a folder with no record is no job to a reader.
    stuck = made.folder / "stuck"
    stuck.mkdir()
    (stuck / "file").touch()
    stuck.chmod(0o500)
    try:
        # The record is gone, though the folder is not: nothing of the job is left to say.
        assert jobs.drop(made) is None
        assert sorted(path.name for path in made.folder.iterdir()) == ["stuck"]
        assert jobs.find(jobs_dir, made.id) is None and jobs.listed(jobs_dir) == []
        assert made._held_here() is None
    finally:
        stuck.chmod(0o700)


@pytest.mark.skipif(os.geteuid() == 0, reason="root removes what a folder's mode forbids")
def test_a_drop_that_cannot_remove_the_record_says_where_it_is_left_and_never_raises(jobs_dir, made) -> None:
    # The record left whole (its folder at 0500, as a read-only or failing disk would leave it): a job that reads lost
    # for good, a run that never ran, so the drop says so for the refusal to say, and still lets the job's lock go.
    record = made.record.read_bytes()
    made.folder.chmod(0o500)
    try:
        left = jobs.drop(made)
        assert left is not None and left.startswith(f"job {made.id} could not be removed: {made.record} is left (")
        assert made._held_here() is None and _free(made.lock) and made.record.read_bytes() == record
        found = jobs.find(jobs_dir, made.id)
        assert found is not None and jobs.state(found) == "lost"
    finally:
        made.folder.chmod(0o700)


@pytest.mark.skipif(os.geteuid() == 0, reason="root removes what a folder's mode forbids")
def test_a_create_that_fails_once_its_record_is_written_says_where_the_record_is_left(jobs_dir, monkeypatch) -> None:
    # The record written, and then an error (a disk's, or a Ctrl-C) before create returns: create drops the job, and
    # where its drop leaves the record, the error it raises says where, as a refused run's refusal says it.
    replace = jobs.store.replace

    def written_then_failing(path: Path, text: str, mode_if_new: int | None = None) -> None:
        replace(path, text, mode_if_new=mode_if_new)
        Path(path).parent.chmod(0o500)
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(jobs.store, "replace", written_then_failing)
    with pytest.raises(OSError) as raised:
        jobs.create(jobs_dir, "deploy", "aw deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    monkeypatch.undo()
    [folder] = [path for path in jobs_dir.iterdir() if path.is_dir()]
    try:
        assert raised.value.errno == errno.EIO
        left = f"job {folder.name} could not be removed: {folder / 'job.json'} is left (Permission denied)"
        assert raised.value.__notes__ == [plain_text(left)]
        assert jobs._key(folder) not in jobs._HELD
    finally:
        folder.chmod(0o700)


def test_a_job_is_dropped_once(made) -> None:
    # A refused run drops its job once (runs.run, card C6): a second drop of it is the caller's mistake, said as what it
    # is, never as a job of another process's (review/code/C21.md 4).
    assert jobs.drop(made) is None
    with pytest.raises(RuntimeError) as raised:
        jobs.drop(made)
    assert str(raised.value) == (
        f"job {made.id} is held by no lock of this process's: dropped already, or made by another, and only the run"
        " that made a job drops it, once"
    )


def test_a_drop_that_could_not_take_the_record_s_short_lock_says_only_what_is_left(made, monkeypatch) -> None:
    # The record's short lock refused (a descriptor limit): the record is not unlinked under it, but the folder's
    # removal takes it, so nothing of the job is left, and the drop says nothing.
    @contextlib.contextmanager
    def refused(_: Path, __: Path) -> Iterator[None]:
        raise OSError(errno.EMFILE, "Too many open files")
        yield

    monkeypatch.setattr(locks, "short", refused)
    assert jobs.drop(made) is None and not made.folder.exists() and made._held_here() is None


def test_a_reader_passes_over_a_folder_half_made_or_half_removed(jobs_dir, made) -> None:
    # The steps of a create and of a drop, each as a reader may meet it: a folder with no record, with a lock and no
    # record, with a record and no lock (the drop's last moment, never read as alive), and one that is no job.
    empty, locked, unlocked = (jobs_dir / f"{n:016x}" for n in (1, 2, 3))
    empty.mkdir()
    locked.mkdir()
    (locked / "lock").touch()
    unlocked.mkdir()
    (unlocked / "job.json").write_text(json.dumps({"id": unlocked.name, "started": 5.0}))
    (jobs_dir / "not-a-job").mkdir()
    (jobs_dir / f"{4:016x}").mkdir()
    (jobs_dir / f"{4:016x}" / "job.json").write_text("{")
    assert [job.id for job in jobs.listed(jobs_dir)] == [made.id, unlocked.name]
    assert [jobs.find(jobs_dir, folder.name) for folder in (empty, locked)] == [None, None]
    assert jobs.state(jobs.find(jobs_dir, unlocked.name)) == "lost"


def test_a_handle_read_across_another_process_s_drop_is_no_such_job(jobs_dir, home) -> None:
    # A reader that found the job a moment before (logs listing the jobs, then asking each one's state; cancel waiting
    # on one) while the run that made it is refused at its locks and drops it: from the record's unlink on, the job is
    # no job, as find says, whether its lock is still held or let go, never running with an empty record, then lost.
    with _run(jobs_dir, "drop", home) as (run, (job_id,)):
        found = jobs.find(jobs_dir, job_id)
        assert jobs.state(found) == "running"
        assert _said(run) == "unlinked"
        assert not found.record.exists() and not _free(found.lock)
        assert jobs.state(found) is None and jobs.find(jobs_dir, job_id) is None
        assert _said(run) == "dropped"
        assert not found.folder.exists() and jobs.state(found) is None
        assert _go(run) == 0


def test_a_reader_never_fails_while_jobs_are_made_and_dropped_beside_it(jobs_dir, home) -> None:
    churn = (
        "import sys, time\n"
        f"sys.path.insert(0, {str(LIB)!r})\n"
        "from claude_vm.runs import job as jobs\n"
        "end = time.monotonic() + 3\n"
        "while time.monotonic() < end:\n"
        "    jobs.drop(jobs.create(sys.argv[1], 'deploy', 'aw deploy a', None, ['a'], {'kind': 'terminal'}, True))\n"
    )
    jobs_dir.mkdir(parents=True)
    other = subprocess.Popen([sys.executable, "-I", "-c", churn, str(jobs_dir)], env=environment(home))
    seen = set()
    try:
        while other.poll() is None:
            for job in jobs.listed(jobs_dir):
                seen.add(jobs.state(job))
                job.read()
    finally:
        if other.poll() is None:
            harness._end(other)
    # None: a job listed a moment before its drop, no job by the time its state is asked.
    assert other.returncode == 0 and seen <= {*jobs.STATES, None}
    assert list(jobs_dir.iterdir()) == []


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (FileNotFoundError(errno.ENOENT, "No such file or directory"), "dropped"),
        (NotADirectoryError(errno.ENOTDIR, "Not a directory"), "dropped"),
        (OSError(errno.EMFILE, "Too many open files"), None),
        (OSError(errno.EIO, "Input/output error"), None),
        (OSError(errno.ESTALE, "Stale file handle"), None),
        (PermissionError(errno.EACCES, "Permission denied"), None),
    ],
)
def test_a_change_is_refused_as_gone_only_where_the_record_is_gone(made, monkeypatch, error, said) -> None:
    # Gone is a job dropped, which cancel says as "no such job": an error reading the record of a job that still runs
    # is raised as itself, never said as a job that is gone. A reader is never refused, and state says no such job only
    # where the record is gone.
    before = _folder(made)

    def refused(*given: object, **named: object) -> None:
        raise error

    monkeypatch.setattr(jobs, "open", refused, raising=False)
    if said is None:
        with pytest.raises(OSError) as raised:
            made.update(stop=None)
        assert raised.value is error
    else:
        with pytest.raises(jobs.Gone, match=said):
            made.update(stop=None)
    assert made.read() == {} and jobs.state(made) == ("running" if said is None else None)
    monkeypatch.undo()
    assert _folder(made) == before


# A record nested past what Python's parser takes, which it says as a RecursionError (review/code/C21.md 3).
DEEP = b"[" * 200_000 + b"]" * 200_000


@pytest.mark.parametrize("written", [b"{", b"[]", b"\xff\xfe", b"", DEEP], ids=["{", "[]", "utf-8", "empty", "deep"])
def test_a_record_that_is_no_record_is_refused_to_a_writer_as_one_that_cannot_be_read(made, written) -> None:
    # Damaged by an outside hand, since a record is replaced whole: refused, and left as it is; a reader reads it as {}.
    made.record.write_bytes(written)
    with pytest.raises(jobs.Gone, match="cannot be read"):
        made.update(stop=None)
    assert made.record.read_bytes() == written and made.read() == {} and jobs.state(made) == "running"


def test_a_record_nested_past_what_is_read_fails_no_listing_of_the_other_jobs(jobs_dir, made) -> None:
    # One such folder made every listing raise, and so `logs` for every job (review/code/C21.md 3): it is passed over.
    damaged = _made(jobs_dir)
    try:
        damaged.record.write_bytes(DEEP)
        assert damaged.read() == {} and jobs.state(damaged) == "running"
        assert [job.id for job in jobs.listed(jobs_dir)] == [made.id]
    finally:
        damaged.record.unlink()
        jobs.drop(damaged)


def test_a_directory_where_the_record_goes_is_no_record(made) -> None:
    made.record.unlink()
    made.record.mkdir()
    try:
        with pytest.raises(jobs.Gone, match="cannot be read"):
            made.update(stop=None)
        assert made.read() == {} and jobs.state(made) == "running" and made.record.is_dir()
    finally:
        made.record.rmdir()


# ---------------------------------------------------------------- a lock that cannot be read ----


@pytest.mark.parametrize(
    "error",
    [OSError(errno.EMFILE, "Too many open files"), PermissionError(errno.EACCES, "Permission denied")],
    ids=["EMFILE", "EACCES"],
)
def test_a_lock_that_cannot_be_read_is_an_error_never_a_free_lock(jobs_dir, home, monkeypatch, error) -> None:
    # Read as free, a living run read lost under a descriptor limit, and another process's rundir.remove then took its
    # directory (review/code/C21.md 1). Only a lock file that is gone is free.
    with _run(jobs_dir, "succeeded", home) as (run, (job_id,)):
        found = jobs.find(jobs_dir, job_id)
        assert found is not None and jobs.lock_held(found) and jobs.state(found) == "running"
        real = os.open

        def refused(where, *given, **named):
            if os.fspath(where) == os.fspath(found.lock):
                raise error
            return real(where, *given, **named)

        monkeypatch.setattr(os, "open", refused)
        for asked in (jobs.lock_held, jobs.state):
            with pytest.raises(OSError) as raised:
                asked(found)
            assert raised.value is error
        monkeypatch.undo()
        assert jobs.state(found) == "running"
        assert _go(run) == 0
    # Once the run has ended, the lock is free and the job reads its outcome.
    assert not jobs.lock_held(found) and jobs.state(found) == "succeeded"


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens what a file's mode forbids")
def test_a_lock_whose_mode_forbids_its_read_is_said_as_that_error(jobs_dir, home) -> None:
    with _run(jobs_dir, "succeeded", home) as (run, (job_id,)):
        found = jobs.find(jobs_dir, job_id)
        found.lock.chmod(0)
        try:
            with pytest.raises(PermissionError):
                jobs.state(found)
        finally:
            found.lock.chmod(0o600)
        assert jobs.state(found) == "running"
        assert _go(run) == 0


def test_a_lock_that_is_gone_is_free_and_a_job_whose_record_is_gone_is_none(jobs_dir, made) -> None:
    gone = _made(jobs_dir)
    assert jobs.lock_held(gone)
    jobs.drop(gone)
    # The folder gone, and the lock with it: free, and no such job.
    assert not jobs.lock_held(gone) and jobs.state(gone) is None
    # The jobs folder a file where a job's folder goes: not a directory, so free too.
    other = jobs.Job(made.record / "0123456789abcdef")
    assert not jobs.lock_held(other) and jobs.state(other) is None


# ---------------------------------------------------------------- the rules ----


def _reads_a_process(rel: str, text: str) -> list[str]:
    """What a module of runs/ does that reads a process's start or the process table: by its text, and by its syntax
    tree a ps run, a pid probed with signal 0, and an import of the walk (unless PROCESS_TABLE lists the module) or
    of today's jobs and their reading of a start."""
    found = [
        f"names {match[0]!r}"
        for match in READS_A_PROCESS.finditer(text)
        if not (rel == CGROUP_READER and OWN_CGROUP.match(text, match.start()))
    ]
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r"ps(\s.*)?", node.value):
            found.append("runs ps")
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "attr", getattr(node.func, "id", "")) == "kill"
            and len(node.args) == 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == 0
        ):
            found.append("probes a pid")
    for module in _imported(tree, _package(LIB / rel) if rel.startswith("claude_vm/") else "claude_vm.runs"):
        if module == "claude_vm.proc" and rel not in PROCESS_TABLE:
            found.append("imports proc")
        if module.startswith(NEVER_IMPORTED):
            found.append(f"imports {module}")
    return found


def test_no_module_of_runs_reads_a_process_s_start_or_the_process_table() -> None:
    modules = [path for path in repo_files("lib/claude_vm/runs", untracked=True) if path.suffix == ".py"]
    assert RUNS / "job.py" in modules, modules
    found = {
        str(path.relative_to(LIB)): problems
        for path in modules
        if (problems := _reads_a_process(str(path.relative_to(LIB)), path.read_text()))
    }
    assert found == {}, "a job's state is its record and its own lock: never a pid, a start or the process table"
    assert all(reason.strip() for reason in PROCESS_TABLE.values())
    assert [rel for rel in PROCESS_TABLE if not (LIB / rel).is_file()] == []


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)])", ["names 'lstart'", "runs ps"]),
        ("open(f'/proc/{pid}/stat').read()", ["names '/proc'"]),
        ("open('/proc/self/cgroup').read()", ["names '/proc'"]),
        ("subprocess.run(['ps', '-axo', 'pid,ppid'])", ["runs ps"]),
        ("os.kill(record['pid'], 0)", ["probes a pid"]),
        ("from claude_vm import proc", ["imports proc"]),
        ("from .. import proc", ["imports proc"]),
        ("from claude_vm.mcp.jobs import started", ["imports claude_vm.mcp.jobs"]),
        ("from claude_vm.desktop import PS_ENV", ["names 'PS_ENV'", "imports claude_vm.desktop"]),
        ("import psutil", ["names 'psutil'"]),
        ("os.kill(pid, signal.SIGINT)", []),
        ("fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)", []),
        ('"the process\'s start is never read"', []),
    ],
)
def test_the_scan_of_runs_sees_each_way_to_read_a_process(source, found) -> None:
    assert _reads_a_process("claude_vm/runs/x.py", source) == found


def test_the_scan_lets_only_the_session_line_s_module_read_its_own_cgroup() -> None:
    # Review 310's low: the one module, the one file; a path that goes on from it, `..` among them, is a read.
    let = [
        source
        for source in (
            "CGROUP = '/proc/self/cgroup'",
            "CGROUP = '/proc/self/cgroup/../stat'",
            "CGROUP = '/proc/self/cgroup.d'",
            "CGROUP = '/proc/self/cgroups'",
            "CGROUP = '/proc/self/stat'",
            "CGROUP = '/proc/1/cgroup'",
        )
        if _reads_a_process(CGROUP_READER, source) == []
    ]
    assert let == ["CGROUP = '/proc/self/cgroup'"]
    assert _reads_a_process("claude_vm/runs/listing.py", "CGROUP = '/proc/self/cgroup'") == ["names '/proc'"]


def test_importing_the_job_module_loads_no_pydantic_and_nothing_heavy(home) -> None:
    # logs, logs <job>, --follow and cancel read a job with the standard library alone.
    loaded = imports_of(module="claude_vm.runs.job", home=home)
    assert {"claude_vm.store", "claude_vm.text", "claude_vm.secret", "claude_vm.schema.patterns"} <= loaded
    # Nor anything of fleet/, which only a job's making and its changes import: the agents' server reads jobs, and
    # loads none of fleet/ (test_aw_mcp_server.py's FORBIDDEN).
    assert not {name for name in loaded if name.startswith("claude_vm.fleet")}, sorted(loaded)
    heavy = {name for name in loaded if name.split(".")[0] in ("pydantic", "ansible", "yaml", "asyncio", "subprocess")}
    assert heavy == set()
