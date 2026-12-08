"""aw cancel: a job stopped by its ID from any terminal, as Ctrl-C stops it at its own (docs/architecture/engine.md
§16.8, runs/stop.py).

What is held: a detached run cancelled from another process ends `cancelled`, exit 130, its stop recorded with where it
came from (`by` cancel, the cancel's terminal or none, its pid), and nothing of its tree left, a process that left its
session among it; a run at a terminal cancelled from a second process, at a terminal of its own, exits 130, the SIGINT
sent to its group where it leads one (a process beside it in the group has it too, as a pipe's other end has a
terminal's Ctrl-C) and to the process alone where it does not (the shell that leads its group never has it); a run that
ignores SIGINT, and one a person stopped, ended with everything under it after the wait, with the line that says so,
its lock free; with no ID the one job that runs stopped, a refusal that lists two, and none said so; a lost job and an
ended job said so, their records left as they were; a job dropped between its find and its stop, no such job; a living
run whose record is damaged, said so and never stopped, never "no such job"; a lock that cannot be read said as its
error; a stop already recorded kept, the run sent its Ctrl-C again. Every job another process holds is made by a Python
of its own, never by the test's, which would hold its lock for the test's life, its interrupts at their defaults
(harness._default_signals), each ended with its tree when the test ends. What aw cancel imports is
tests/unit/test_aw_cli_imports.py's.
"""

from __future__ import annotations

import errno
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import harness
import pytest
from aw_kit import aw_at_a_terminal, run_aw
from harness import REPO

from claude_vm import proc
from claude_vm.fleet import paths
from claude_vm.runs import attached, children, stop
from claude_vm.runs import job as jobs
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, VERBS

# A job made by a Python of its own, as its mode says: ended, lost (its process gone with no end written), ignoring
# SIGINT with a process in a session of its own under it (orphans: under a child that a SIGINT ends, so that it is left
# under PID 1, as ansible-core's task worker is once its playbook has gone), or waiting on its standard input until a
# Ctrl-C, which it takes as a run does, its end written. Waiting, it takes two words on its input: end, its outcome
# written with its lock still held, as a run that has written its end and is closing; and die, its process gone with no
# end written. Told closes, it waits as well, and takes 4 s to close once its Ctrl-C's end is written. It says its ID
# first, and the pid of what it started where it started one.
JOB = r"""
import os, signal, subprocess, sys, time
ORPHAN = (
    "import signal, subprocess, sys, time\n"
    "signal.signal(signal.SIGINT, signal.SIG_DFL)\n"
    "left = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'], start_new_session=True)\n"
    "print(left.pid, flush=True)\n"
    "time.sleep(600)\n"
)
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from claude_vm.runs import job as jobs
jobs_dir, mode = sys.argv[2], sys.argv[3]
made = jobs.create(Path(jobs_dir), "deploy", "aw deploy alpha", "pve", [], {"kind": "detach"}, False)
if mode == "ended":
    made.emit("end", None, "deployed", outcome="succeeded", exit=0)
    print(made.id, flush=True)
    sys.exit(0)
if mode == "lost":
    print(made.id, flush=True)
    os._exit(0)
if mode in ("ignores", "orphans"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if mode == "ignores":
        left = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
        print(made.id, left.pid, flush=True)
    else:
        child = subprocess.Popen([sys.executable, "-c", ORPHAN], stdout=subprocess.PIPE, text=True)
        print(made.id, child.stdout.readline().strip(), child.pid, flush=True)
    time.sleep(600)
signal.signal(signal.SIGINT, signal.default_int_handler)
print(made.id, flush=True)
try:
    for line in sys.stdin:
        if line.strip() == "end":
            made.emit("end", None, "deployed", outcome="succeeded", exit=0)
            print("ended", flush=True)
        elif line.strip() == "die":
            os._exit(0)
except KeyboardInterrupt:
    print("interrupted", flush=True)
    made.emit("end", None, "cancelled", outcome="cancelled", exit=130)
    if mode == "closes":
        time.sleep(4)
        print("closed", flush=True)
    sys.exit(130)
"""
# A cancel in a Python of its own, its wait made short, cut where its SIGKILL has stopped the run and is ending what is
# under it: the signal it is given is sent to itself as proc.end_under begins.
CUT = r"""
import os, resource, signal, sys
sys.path.insert(0, sys.argv[1])
signal.signal(signal.SIGQUIT, signal.SIG_DFL)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
from claude_vm import proc
from claude_vm.runs import stop
job_id, signum = sys.argv[2], int(sys.argv[3])
stop.GRACE, stop.SETTLE = 0, 2
real = proc.end_under


def cut(*args, **given):
    os.kill(os.getpid(), signum)
    return real(*args, **given)


proc.end_under = cut
sys.exit(stop.cancel(None, job=job_id))
"""


# A whole run through runs.run, in a Python of its own, attached or detached as told: its body starts a child in a
# group of its own, which starts a process in a session of its own, as ansible-core's task worker does, and writes both
# pids to the file it is given; then the run says its job's ID and waits for its stop, and returns 130. Told blocks, it
# is detached, and its body starts a child meant to outlive it (children.outlive, as aw code's editor), writes its pid
# to the file and blocks the loop, so the first Ctrl-C, which is the loop's to take, is never taken. Told lingers, it
# is detached, starts nothing, and takes its Ctrl-C without ending, so that only the ladder's grace or a second ends it.
# The ladder's grace is its last argument (_run_argv).
RUN = r"""
import asyncio, os, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from claude_vm import runs
from claude_vm.runs import attached, children
jobs_dir, how, pids = sys.argv[2], sys.argv[3], Path(sys.argv[4])
attached.STOP_GRACE = float(sys.argv[5])
LEAVES = (
    "import os, subprocess, sys, time\n"
    "left = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'], start_new_session=True)\n"
    "open(sys.argv[1], 'w').write(f'{os.getpid()} {left.pid}')\n"
    "time.sleep(600)\n"
)


async def body(ctx):
    if how == "blocks":
        kept = children.outlive(ctx.job, [sys.executable, "-c", "import time; time.sleep(600)"], dict(os.environ))
        pids.write_text(f"{kept.pid} {kept.pid}")
        print(ctx.job.id, flush=True)
        time.sleep(600)
    if how == "lingers":
        print(ctx.job.id, flush=True)
        await ctx.cancelled.wait()
        await asyncio.sleep(600)
    argv = [sys.executable, "-I", "-c", LEAVES, str(pids)]
    null = subprocess.DEVNULL
    await children.start(ctx.job, argv, children.GROUP, dict(os.environ), null, null, null, children.PROGRAM)
    while not (pids.exists() and len(pids.read_text().split()) == 2):
        await asyncio.sleep(0.05)
    print(ctx.job.id, flush=True)
    await ctx.cancelled.wait()
    return 130


at_a_terminal = how == "attached"
draft = runs.Draft(
    Path(jobs_dir), "deploy", "aw deploy alpha", "pve", [], {"kind": "terminal" if at_a_terminal else "detach"},
    at_a_terminal, values={"names": ["alpha"]}, lock_machines=[("pve", "alpha")],
)
sys.exit(runs.run(draft, body))
"""
# RUN's grace where a test waits it out: its child is a PROGRAM, never sent the SIGINT, so only the grace's end ends it
# (A45; the product's own, attached.STOP_GRACE, is held at 30 by test_aw_attached.py).
GRACE = 3


def _run_argv(jobs_dir: Path, how: str, pids: Path, grace: float = GRACE) -> list[str]:
    return [sys.executable, "-I", "-c", RUN, str(REPO / "lib"), str(jobs_dir), how, str(pids), str(grace)]


# What shares a run's process group, as a pipe's other end does at a terminal: it says it was interrupted, if it was.
PARTNER = r"""
import signal, sys
signal.signal(signal.SIGINT, signal.default_int_handler)
print("ready", flush=True)
try:
    sys.stdin.read()
except KeyboardInterrupt:
    print("interrupted", flush=True)
"""
# The shell a run at a terminal may run under, leading the group the run is in: it says whether it had a SIGINT of its
# own, and the run's exit status.
SHELL = 'trap "echo shell-interrupted" INT; "$@"; echo "exit $?"'
JOB_ID = re.compile(r"[0-9a-f]{16}")


@pytest.fixture
def jobs_dir(home: Path) -> Path:
    """The jobs folder of the test's own fleet home, as fleet/paths.py names it."""
    return paths.jobs_dir(paths.home(REPO))


def _drives(home: Path) -> str:
    """The line cancel says first, before its handler: the fleet AGENT_WAREHOUSE_HOME names, the kit's, whose job it
    stops (review 213, finding 2)."""
    return f"aw drives the fleet in {home}, which {paths.VARIABLE} names\n"


@pytest.fixture
def started() -> Iterator[list[subprocess.Popen]]:
    """The processes a test starts, each ended with its tree, and its streams closed, when the test ends."""
    processes: list[subprocess.Popen] = []
    try:
        yield processes
    finally:
        for process in processes:
            if process.poll() is None:
                harness._end(process)
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream:
                    stream.close()


def _start(started: list[subprocess.Popen], argv: list[str], **given) -> subprocess.Popen:
    given.setdefault("stdin", subprocess.PIPE)
    process = subprocess.Popen(
        argv, stdout=subprocess.PIPE, text=True, preexec_fn=harness._default_signals, **given
    )  # signal alone, safe beside xdist's thread
    started.append(process)
    return process


def _job(started: list[subprocess.Popen], jobs_dir: Path, mode: str) -> tuple[subprocess.Popen, list[str]]:
    """A job in a Python of its own (JOB), in a session of its own, and what it said first: its ID, and a pid."""
    argv = [sys.executable, "-I", "-c", JOB, str(REPO / "lib"), str(jobs_dir), mode]
    process = _start(started, argv, start_new_session=True)
    said = (process.stdout.readline() if process.stdout else "").split()
    assert said and jobs.find(jobs_dir, said[0]) is not None, said
    if mode in ("ended", "lost"):
        assert process.wait(timeout=60) == 0
    return process, said


def _said_id(process: subprocess.Popen) -> str:
    """The job's ID a run says on its standard output: the first line that is one, past anything said before it."""
    for _ in range(100):
        line = (process.stdout.readline() if process.stdout else "").strip()
        if JOB_ID.fullmatch(line) or not line:
            return line
    return ""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _until(done, within: float = 30, what: str = "it") -> None:
    end = time.monotonic() + within
    while not done():
        if time.monotonic() > end:
            pytest.fail(f"{what} did not come within {within} seconds")
        time.sleep(0.05)


def _pids(path: Path) -> list[int]:
    _until(lambda: path.exists() and len(path.read_text().split()) == 2, what="the run's child")
    return [int(each) for each in path.read_text().split()]


def _stop_of(job: jobs.Job) -> dict:
    found = job.read().get("stop")
    assert isinstance(found, dict), job.read()
    return found


# ---------------------------------------------------------------- a run stopped ----


def test_a_detached_run_cancelled_from_another_process_ends_cancelled_with_its_origin_and_no_tree_left(
    home, jobs_dir, tmp_path, started
) -> None:
    argv = _run_argv(jobs_dir, "detached", tmp_path / "pids")
    run = _start(started, argv, stdin=subprocess.DEVNULL, start_new_session=True)
    job_id = _said_id(run)
    job = jobs.find(jobs_dir, job_id)
    assert job is not None and jobs.state(job) == "running", job_id
    tree = _pids(tmp_path / "pids")
    began = time.time()
    ran = run_aw("cancel", job_id, home=home, timeout=120)
    assert ran.returncode == EXITS["done"], ran
    assert ran.stderr == _drives(home) + stop.STOPPING.format(id=job_id, grace=stop.GRACE) + "\n", ran.stderr
    assert ran.stdout == f"Job {job_id} cancelled, exit 130.\n", ran.stdout
    assert run.wait(timeout=60) == 130
    record = job.read()
    assert (record["outcome"], record["exit"], record["starter"]) == ("cancelled", 130, {"kind": "detach"}), record
    # Review 310's low: a cancel's stop is said as the cancel's, never a Ctrl-C nobody typed.
    assert re.fullmatch(r"stopped by \S*aw cancel", record["why"]), record
    stopped = _stop_of(job)
    assert stopped["by"] == stop.BY and stopped["terminal"] is None, stopped
    assert isinstance(stopped["pid"], int) and stopped["pid"] not in (os.getpid(), run.pid), stopped
    assert began <= stopped["at"] <= time.time(), stopped
    # Its tree: the child in a group of its own and the process that left for a session of its own, both ended.
    for pid in tree:
        _until(lambda pid=pid: not _alive(pid), what=f"the end of {pid}")


@pytest.mark.parametrize("leads", [True, False], ids=["leading its group", "under a shell that leads it"])
def test_a_run_at_a_terminal_cancelled_from_a_second_terminal_exits_130_its_group_interrupted_where_it_leads_it(
    home, jobs_dir, tmp_path, started, leads
) -> None:
    run_argv = _run_argv(jobs_dir, "attached", tmp_path / "pids")
    argv = run_argv if leads else ["/bin/sh", "-c", SHELL, "sh", *run_argv]
    run = _start(started, argv, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, process_group=0)
    job_id = _said_id(run)
    job = jobs.find(jobs_dir, job_id)
    assert job is not None and job.read()["attached"] is True, job_id
    partner = None
    if leads:
        assert job.read()["pid"] == run.pid
        partner = _start(started, [sys.executable, "-I", "-c", PARTNER], process_group=run.pid)
        assert partner.stdout is not None and partner.stdout.readline() == "ready\n"
    else:
        assert job.read()["pid"] != run.pid and os.getpgid(job.read()["pid"]) == run.pid
    tree = _pids(tmp_path / "pids")
    rc, output = aw_at_a_terminal("cancel", job_id, home=home, timeout=120)
    said = output.decode(errors="replace")
    assert rc == EXITS["done"] and f"Job {job_id} cancelled, exit 130." in said, said
    assert job.read()["outcome"] == "cancelled" and job.read()["exit"] == 130, job.read()
    # Where it came from: the cancel's own terminal.
    stopped = _stop_of(job)
    assert stopped["by"] == stop.BY and str(stopped["terminal"]).startswith("/dev/"), stopped
    if leads:
        _, err = run.communicate(timeout=60)
        assert run.returncode == 130
        # Its input closed, the partner ends whether or not it had the SIGINT, and says whether it had.
        assert partner is not None and partner.communicate(timeout=30)[0] == "interrupted\n"
    else:
        rest, err = run.communicate(timeout=60)
        assert rest.splitlines()[-1:] == ["exit 130"] and "shell-interrupted" not in rest, rest
    # Experiment 63's W3, as the run says it: who stopped it, from the cancel's terminal.
    assert re.search(r"^aw: stopped by \S*aw cancel from /dev/\S+: ", err, re.M), err
    for pid in tree:
        _until(lambda pid=pid: not _alive(pid), what=f"the end of {pid}")


@pytest.mark.parametrize("mode", ["ignores", "stopped"])
def test_a_run_that_does_not_end_at_its_ctrl_c_is_ended_after_the_wait_with_the_line_that_says_so(
    home, jobs_dir, started, monkeypatch, capsys, mode
) -> None:
    # The wait is the ladder's grace and its settle, made short here: a run that ignores SIGINT, and one a person
    # stopped, which takes no signal but SIGKILL until it is continued, are ended with what is under them.
    monkeypatch.setattr(stop, "GRACE", 0)
    monkeypatch.setattr(stop, "SETTLE", 2)
    process, said = _job(started, jobs_dir, "ignores" if mode == "ignores" else "waits")
    job = jobs.Job(jobs_dir / said[0])
    if mode == "stopped":
        os.kill(process.pid, signal.SIGSTOP)
    assert stop.cancel(None, job=job.id) == EXITS["done"]
    out, err = capsys.readouterr()
    assert stop.AGAIN.format(id=job.id, wait=2) in err and stop.KILLED.format(id=job.id, settle=2) in err, err
    assert out == jobs.LOST.format(id=job.id) + "\n", out
    assert process.wait(timeout=30) == -signal.SIGKILL
    assert not jobs.lock_held(job) and _stop_of(job)["by"] == stop.BY
    for pid in [int(each) for each in said[1:]]:
        _until(lambda pid=pid: not _alive(pid), what=f"the end of {pid}")


def test_the_wait_is_the_ladder_s_grace_and_its_settle_and_the_table_names_the_handler() -> None:
    # A cancel waits as long as the run gives what it started after a Ctrl-C, and the run's own settle after it.
    assert (stop.GRACE, stop.SETTLE) == (attached.STOP_GRACE, attached.SETTLE)
    assert VERBS["cancel"].handler == "runs.stop:cancel"


def test_a_stop_already_recorded_is_kept_and_the_run_has_its_ctrl_c_again(home, jobs_dir, started) -> None:
    process, said = _job(started, jobs_dir, "waits")
    job = jobs.Job(jobs_dir / said[0])
    first = {"by": "terminal", "at": 1.0}
    job.update(stop=first)
    assert jobs.state(job) == "cancelling"
    ran = run_aw("cancel", job.id, home=home, timeout=120)
    assert ran.returncode == EXITS["done"] and ran.stdout == f"Job {job.id} cancelled, exit 130.\n", ran
    assert ran.stderr == _drives(home) + stop.ALREADY.format(id=job.id) + "\n", ran.stderr
    assert process.communicate(timeout=60)[0] == "interrupted\n"
    assert job.read()["stop"] == first


# ---------------------------------------------------------------- which job ----


def test_no_id_with_one_job_running_stops_that_one(home, jobs_dir, started) -> None:
    _job(started, jobs_dir, "ended")
    process, said = _job(started, jobs_dir, "waits")
    ran = run_aw("cancel", home=home, timeout=120)
    assert ran.returncode == EXITS["done"] and ran.stdout == f"Job {said[0]} cancelled, exit 130.\n", ran
    # Experiment 63's W4: the line names the job's command and what started it, which may be another than this person.
    named = f"{said[0]} (aw deploy alpha, started detached)"
    assert ran.stderr == _drives(home) + stop.STOPPING.format(id=named, grace=stop.GRACE) + "\n", ran.stderr
    assert process.wait(timeout=60) == 130


def test_no_id_with_two_jobs_running_is_refused_listing_both_and_stops_neither(home, jobs_dir, started) -> None:
    made = [_job(started, jobs_dir, "waits") for _ in range(2)]
    ran = run_aw("cancel", home=home, timeout=120)
    assert ran.returncode == EXITS["refused"] and ran.stdout == "", ran
    drives, head, *rows = ran.stderr.splitlines()
    assert (f"{drives}\n", head) == (_drives(home), "error: 2 jobs run, and cancel stops one: name it"), ran.stderr
    ids = [said[0] for _, said in made]
    assert sorted(row.split()[-1] for row in rows) == sorted(ids), rows
    for row in rows:
        line = printer.line("cancel", {"job": row.split()[-1]}, refused=False)
        assert row == f"  aw deploy alpha: {line}", row
    for process, said in made:
        job = jobs.Job(jobs_dir / said[0])
        assert process.poll() is None and jobs.state(job) == "running" and job.read().get("stop") is None


def test_no_id_with_no_job_running_says_so(home, jobs_dir, started) -> None:
    _job(started, jobs_dir, "ended")
    ran = run_aw("cancel", home=home, timeout=120)
    assert (ran.returncode, ran.stdout, ran.stderr) == (EXITS["done"], f"No job runs in {jobs_dir}.\n", _drives(home))


# ---------------------------------------------------------------- nothing to stop ----


@pytest.mark.parametrize("mode", ["lost", "ended"])
def test_a_lost_job_and_an_ended_job_are_said_so_and_their_records_left_as_they_were(
    home, jobs_dir, started, mode
) -> None:
    _, said = _job(started, jobs_dir, mode)
    job = jobs.Job(jobs_dir / said[0])
    kept = job.record.read_bytes()
    ran = run_aw("cancel", job.id, home=home, timeout=120)
    lost = jobs.LOST.format(id=job.id) + "\n"
    ended = f"Job {job.id} has ended already: succeeded.\n"
    said = (EXITS["done"], lost if mode == "lost" else ended, _drives(home))
    assert (ran.returncode, ran.stdout, ran.stderr) == said, ran
    assert job.record.read_bytes() == kept


def test_an_id_of_no_job_is_no_such_job(home, jobs_dir) -> None:
    ran = run_aw("cancel", "0123456789abcdef", home=home, timeout=120)
    logs = printer.line("logs", {}, refused=False)
    no_such = f"error: there is no job 0123456789abcdef in {jobs_dir}: {logs} lists the jobs\n"
    assert (ran.returncode, ran.stdout, ran.stderr) == (EXITS["refused"], "", _drives(home) + no_such), ran


def test_a_job_dropped_between_its_find_and_its_stop_is_no_such_job_and_nothing_is_signalled(
    home, jobs_dir, started, monkeypatch, capsys
) -> None:
    process, said = _job(started, jobs_dir, "waits")

    def dropped(self, change, *, first=False):
        self.record.unlink()
        raise jobs.Gone(f"job {self.id} has no record to change: it was dropped")

    monkeypatch.setattr(jobs.Job, "_change", dropped)
    assert stop.cancel(None, job=said[0]) == EXITS["refused"]
    out, err = capsys.readouterr()
    assert out == "" and err.startswith(f"error: there is no job {said[0]} in "), err
    time.sleep(0.5)
    assert process.poll() is None


def test_a_living_run_whose_record_is_damaged_is_said_so_never_no_such_job_and_not_stopped(
    home, jobs_dir, started
) -> None:
    process, said = _job(started, jobs_dir, "waits")
    job = jobs.Job(jobs_dir / said[0])
    job.record.write_text("{")
    ran = run_aw("cancel", job.id, home=home, timeout=120)
    assert ran.returncode == EXITS["refused"] and ran.stdout == "", ran
    damaged = f"error: job {job.id}'s record cannot be read, so its run is not stopped: "
    assert ran.stderr.startswith(_drives(home) + damaged), ran.stderr
    assert "there is no job" not in ran.stderr
    time.sleep(0.5)
    assert process.poll() is None


def test_a_lock_that_cannot_be_read_is_said_as_its_error(home, jobs_dir, started, monkeypatch, capsys) -> None:
    _, said = _job(started, jobs_dir, "ended")

    def unreadable(job):
        raise OSError(errno.EMFILE, "Too many open files")

    monkeypatch.setattr(jobs, "lock_held", unreadable)
    assert stop.cancel(None, job=said[0]) == EXITS["refused"]
    out, err = capsys.readouterr()
    assert (out, err) == ("", f"error: job {said[0]}'s lock cannot be read (Too many open files): it is not stopped\n")


# ---------------------------------------------------------------- the stop, only while the run lives ----


@pytest.mark.parametrize("end", ["its outcome written", "its process gone"])
def test_a_run_that_ends_just_before_its_stop_is_written_gets_no_stop_and_no_signal(
    home, jobs_dir, started, monkeypatch, capsys, end
) -> None:
    # Review 114's p3 and p3b: the run's end lands between cancel's reading of its state and the change of its record,
    # put there by a stand-in for _terminal, which cancel calls as it makes its stop. The change itself asks whether
    # the run has ended (an outcome written, or its lock free), so no stop goes into an ended or a lost job's record,
    # and no SIGINT reaches a run that has written its end.
    process, said = _job(started, jobs_dir, "waits")
    job = jobs.Job(jobs_dir / said[0])
    assert process.stdin is not None and process.stdout is not None

    def ending() -> None:
        if end == "its outcome written":
            process.stdin.write("end\n")
            process.stdin.flush()
            assert process.stdout.readline() == "ended\n"
            assert jobs.lock_held(job)
        else:
            process.stdin.write("die\n")
            process.stdin.flush()
            assert process.wait(timeout=60) == 0

    monkeypatch.setattr(stop, "_terminal", ending)
    assert stop.cancel(None, job=job.id) == EXITS["done"]
    out, err = capsys.readouterr()
    if end == "its outcome written":
        assert (out, err) == (f"Job {job.id} has ended already: succeeded.\n", ""), (out, err)
        assert process.communicate(timeout=60)[0] == "", "the run had a SIGINT after its end"
    else:
        lost = jobs.LOST.format(id=job.id) + "\n"
        assert (out, err) == (lost, ""), (out, err)
    assert job.read().get("stop") is None, job.read()


def test_a_record_that_names_no_process_gets_no_stop(home, jobs_dir, started) -> None:
    # Review 114's p8: nothing can be sent, so nothing is recorded, and the job never reads cancelling for a stop that
    # was never sent.
    process, said = _job(started, jobs_dir, "waits")
    job = jobs.Job(jobs_dir / said[0])
    record = json.loads(job.record.read_text())
    job.record.write_text(json.dumps({**record, "pid": "x"}, indent=2) + "\n")
    ran = run_aw("cancel", job.id, home=home, timeout=120)
    no_process = f"error: job {job.id}'s record names no process to stop\n"
    assert (ran.returncode, ran.stdout, ran.stderr) == (EXITS["refused"], "", _drives(home) + no_process), ran
    assert job.read().get("stop") is None and jobs.state(job) == "running" and process.poll() is None


def test_a_run_whose_loop_is_blocked_ends_at_its_second_ctrl_c_and_spares_what_it_meant_to_outlive_it(
    home, jobs_dir, tmp_path, started, monkeypatch, capsys
) -> None:
    # Review 114's p2 and p2b: the first Ctrl-C is the loop's to take, and the loop is blocked; the second is the
    # ladder's own end at once, from the signal's handler, which ends the run's tree but what it meant to outlive it
    # (children.outlive's `outliving`), and writes the run's end. A SIGKILL from cancel, which cannot know what the run
    # meant to outlive it, would end that child too: it is kept for a run whose handler cannot run.
    monkeypatch.setattr(stop, "GRACE", 0)
    argv = _run_argv(jobs_dir, "blocks", tmp_path / "pids")
    run = _start(started, argv, stdin=subprocess.DEVNULL, start_new_session=True)
    job = jobs.Job(jobs_dir / _said_id(run))
    kept = _pids(tmp_path / "pids")[0]
    try:
        assert stop.cancel(None, job=job.id) == EXITS["done"]
        out, err = capsys.readouterr()
        assert stop.AGAIN.format(id=job.id, wait=stop.SETTLE) in err and "SIGKILL" not in err, err
        assert out == f"Job {job.id} cancelled, exit 130.\n", out
        assert run.wait(timeout=60) == 130
        why = re.fullmatch(r"stopped by \S*aw cancel, then ended at once by a second", job.read()["why"])
        assert job.read()["outcome"] == "cancelled" and why, job.read()
        assert _alive(kept), "the child the run meant to outlive it was ended"
    finally:
        if _alive(kept):
            os.kill(kept, signal.SIGKILL)


def test_what_left_the_run_s_tree_during_the_wait_is_ended_by_the_read_before_the_signal(
    home, jobs_dir, started, monkeypatch, capsys
) -> None:
    # Review 114's R1: the run's child ends at the SIGINT and leaves its own child, in a session of its own, under
    # PID 1, where nothing under the run leads to it any more. Only the tree read before the signal does.
    monkeypatch.setattr(stop, "GRACE", 0)
    monkeypatch.setattr(stop, "SETTLE", 2)
    process, said = _job(started, jobs_dir, "orphans")
    job = jobs.Job(jobs_dir / said[0])
    left, child = int(said[1]), int(said[2])
    try:
        assert stop.cancel(None, job=job.id) == EXITS["done"]
        assert capsys.readouterr().out == jobs.LOST.format(id=job.id) + "\n"
        assert process.wait(timeout=30) == -signal.SIGKILL
        _until(lambda: not _alive(left), what=f"the end of {left}, left by {child}")
    finally:
        if _alive(left):
            os.kill(left, signal.SIGKILL)


def test_a_run_under_a_shell_that_does_not_end_is_ended_and_the_shell_s_group_spared(
    home, jobs_dir, started, monkeypatch, capsys
) -> None:
    # Review 114's p1: a run that ignores SIGINT under a shell that leads its group, beside a process of that group's
    # that is not the job's. The SIGKILL goes to the run and what is under it, and never to the shell's group: the shell
    # says the run's exit, 137, and its other process lives.
    monkeypatch.setattr(stop, "GRACE", 0)
    monkeypatch.setattr(stop, "SETTLE", 2)
    run_argv = [sys.executable, "-I", "-c", JOB, str(REPO / "lib"), str(jobs_dir), "ignores"]
    beside = 'sleep 600 >/dev/null & echo "$!"; "$@"; echo "exit $?"'
    shell = _start(started, ["/bin/sh", "-c", beside, "sh", *run_argv], start_new_session=True)
    assert shell.stdout is not None
    sibling = int(shell.stdout.readline())
    try:
        said = shell.stdout.readline().split()
        job = jobs.Job(jobs_dir / said[0])
        pid = job.read()["pid"]
        assert (os.getpgid(sibling), os.getpgid(pid)) == (shell.pid, shell.pid) and pid != shell.pid
        assert stop.cancel(None, job=job.id) == EXITS["done"]
        assert capsys.readouterr().out == jobs.LOST.format(id=job.id) + "\n"
        out = shell.communicate(timeout=60)[0]
        assert (shell.returncode, out) == (0, "exit 137\n"), (shell.returncode, out)
        assert _alive(sibling), "the shell's other process was ended"
        _until(lambda: not _alive(int(said[1])), what=f"the end of {said[1]}")
    finally:
        if _alive(sibling):
            os.kill(sibling, signal.SIGKILL)


def test_a_cancel_of_a_job_stopping_already_says_it_ends_it_now(
    home, jobs_dir, tmp_path, started, monkeypatch, capsys
) -> None:
    # Review 114's p4: a run that has taken its Ctrl-C and is still in its grace, cancelled. Its second SIGINT is the
    # ladder's Ctrl-C twice, which ends it at once, and cancel says so rather than a grace the run no longer has.
    # The product's grace: only the cancel's second Ctrl-C may end the run before the assertions below read it.
    argv = _run_argv(jobs_dir, "lingers", tmp_path / "pids", attached.STOP_GRACE)
    run = _start(started, argv, stdin=subprocess.DEVNULL, start_new_session=True)
    job = jobs.Job(jobs_dir / _said_id(run))
    os.kill(run.pid, signal.SIGINT)
    _until(lambda: jobs.state(job) == "cancelling", what="the run's first Ctrl-C taken")
    began = time.monotonic()
    assert stop.cancel(None, job=job.id) == EXITS["done"]
    out, err = capsys.readouterr()
    assert (out, err) == (f"Job {job.id} cancelled, exit 130.\n", stop.ALREADY.format(id=job.id) + "\n"), (out, err)
    assert time.monotonic() - began < stop.GRACE, "the second Ctrl-C did not end the run at once"
    assert run.wait(timeout=60) == 130
    assert (job.read()["why"], job.read()["stop"]["by"]) == (attached.BY_CTRL_C_TWICE, "terminal"), job.read()


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM, signal.SIGQUIT])
def test_a_cancel_cut_while_it_kills_the_run_never_leaves_the_run_stopped(home, jobs_dir, started, signum) -> None:
    # Review 114b's q2 and review/code/A55-390.md H1: the run is stopped (SIGSTOP) before what is under it is ended, and
    # killed last. A Ctrl-C, a SIGTERM, a SIGHUP or a Ctrl-\ (SIGQUIT at its default) at the cancel in between waits
    # until the run's SIGKILL is sent, which nothing skips, so the run is never left stopped for good, holding its
    # locks.
    process, said = _job(started, jobs_dir, "ignores")
    job = jobs.Job(jobs_dir / said[0])
    left = int(said[1])
    try:
        cut = _start(started, [sys.executable, "-I", "-c", CUT, str(REPO / "lib"), job.id, str(int(signum))])
        assert cut.wait(timeout=60) == (EXITS["cancelled"] if signum == signal.SIGINT else -signum)
        assert process.wait(timeout=30) == -signal.SIGKILL, "the run was left stopped"
        _until(lambda: not jobs.lock_held(job), what="the job's lock freed")
        assert jobs.state(job) == "lost"
    finally:
        if _alive(left):
            os.kill(left, signal.SIGKILL)


def test_the_cancel_s_last_kill_ends_what_carries_the_job_s_mark(jobs_dir, monkeypatch) -> None:
    """review/code/A55-386.md L4: the cancel's last kill, of a run still holding its lock, ends what carries the job's
    mark too, as the run's own end does: a worker whose parent exited before the cancel's snapshot."""
    asked = []
    monkeypatch.setattr(proc, "end_under", lambda *_, **given: asked.append(given.get("marked")) or [])
    run = subprocess.Popen(["sleep", "30"])
    job = jobs.create(jobs_dir, "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    try:
        stop._killed(job, run.pid, {})
        assert run.wait(timeout=10) == -signal.SIGKILL
        assert asked == [(children.MARKER, job.id)]
    finally:
        run.kill()
        run.wait()
        jobs.drop(job)


def test_a_run_that_writes_its_end_while_its_tree_is_read_has_no_sigint(
    home, jobs_dir, started, monkeypatch, capsys
) -> None:
    # Review 114b's q3: the run writes its outcome after its stop is recorded and before the SIGINT, put there by a
    # stand-in for proc.snapshot. The state asked again before the signal says it has ended, and it is not signalled.
    from claude_vm import proc

    process, said = _job(started, jobs_dir, "waits")
    job = jobs.Job(jobs_dir / said[0])
    assert process.stdin is not None and process.stdout is not None
    real = proc.snapshot

    def ending(pid: int) -> dict[int, str]:
        process.stdin.write("end\n")
        process.stdin.flush()
        assert process.stdout.readline() == "ended\n"
        return real(pid)

    monkeypatch.setattr(proc, "snapshot", ending)
    assert stop.cancel(None, job=job.id) == EXITS["done"]
    assert capsys.readouterr() == (f"Job {job.id} has ended already: succeeded.\n", "")
    assert process.communicate(timeout=60)[0] == "", "the run had a SIGINT after its end"


def test_a_run_that_has_written_its_end_and_is_closing_at_the_wait_s_end_gets_its_settle(
    home, jobs_dir, started, monkeypatch, capsys
) -> None:
    # Review 114b's q1: the run has written its end at its Ctrl-C and is still closing when the wait ends. It is sent
    # no second Ctrl-C, since its state is its outcome, and it has SETTLE more to close before any SIGKILL.
    monkeypatch.setattr(stop, "GRACE", 0)
    monkeypatch.setattr(stop, "SETTLE", 3)
    process, said = _job(started, jobs_dir, "closes")
    job = jobs.Job(jobs_dir / said[0])
    assert stop.cancel(None, job=job.id) == EXITS["done"]
    out, err = capsys.readouterr()
    assert (out, err) == (f"Job {job.id} cancelled, exit 130.\n", stop.STOPPING.format(id=job.id, grace=0) + "\n")
    assert process.communicate(timeout=60) == ("interrupted\nclosed\n", None)
    assert process.returncode == 130
