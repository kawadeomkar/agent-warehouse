"""A detached run: the same program in a session of its own, which makes its own job, takes its own locks, writes its
own record and keeps its own limit (docs/architecture/engine/8-runs.md §16.8, runs/detached.py).

What is held, against a stand-in of the program (STANDIN: tools/aw's own main, every verb's handler a stand-in run that
prints, emits and ends, through runs.run) started as a person starts aw: the record, the text log and the exit record of
a detached run; the starter returning only once the run has said it is under way, with what the run said before said
again; a refusal at the locks said by the starter, exit 1, no job's folder left, and the run proceeding once the holder
has ended; a run that ends before it is under way ending the starter with its status; a SIGKILL reading lost; a limit of
two seconds ending a run that sleeps, failed with the deadline as why, and a stop asked first staying its end; the run
outliving its starter and a closed pseudo-terminal; a step whose connection was lost once its command began saying so in
its record, attached and detached, and in logs <id>; its log followed with logs <id> --follow; the two lines the starter
prints the printer's, parsed back to the same values; each of the seven verbs the table marks changes started detached,
and --detach on every other verb an unknown option, refused before anything runs; the caller's environment, a proxy
among it, and the program as started reaching the run; no word in time, or a Ctrl-C of the starter's, ending the run
with what it started, a process that left its group among it; start_detached's child unmarked, in a session of its own,
on /dev/null, its standard output and error the one pipe, and never handed a lock; and the limit's default the
setting's. Every child a test starts has its interrupts at their defaults (harness._default_signals), and every run a
test leaves is ended with its tree (claude_vm.proc) when the test ends.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import aw_machine
import harness
import pytest
from aw_kit import environment, run_aw
from harness import REPO

from claude_vm import runs
from claude_vm.cli import parse
from claude_vm.fleet import paths, registry
from claude_vm.runs import attached, children, detached
from claude_vm.runs import job as jobs
from claude_vm.schema import check as checks
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, VERBS
from claude_vm.ssh import runner

# The machine every stand-in run names, by its identity, and its name.
IDENTITY = "agent-warehouse-4c4c4544-0042-3510-8051-b4c04f4e4b33"
# A program that is tools/aw's own main with every verb's handler a stand-in run: it says what it was told to before its
# run, then makes its job through runs.run, its body printing a line, emitting a stage, a report of what it was given
# and its machine's end, after a sleep where it is told one. What it is told comes in its environment, which a detached
# run keeps from its starter.
STANDIN = r"""
import asyncio, dataclasses, os, sys, time
sys.path.insert(0, {lib!r})
from pathlib import Path
from claude_vm import runs
from claude_vm.cli import dispatch, main
from claude_vm.fleet import paths
from claude_vm.runs import textlog
from claude_vm.schema import printer, words

IDENTITY = {identity!r}
env = os.environ


def handler(verb):
    def standing_in(run, **values):
        Path(env["STANDIN_PIDS"], str(os.getpid())).write_text(verb)
        if env.get("STANDIN_REFUSE"):
            print(env["STANDIN_REFUSE"], file=sys.stderr)
            return 1
        if env.get("STANDIN_EXIT"):
            return int(env["STANDIN_EXIT"])
        if env.get("STANDIN_HALF"):
            sys.stderr.write(env["STANDIN_HALF"])
            sys.stderr.flush()
        if env.get("STANDIN_BEFORE"):
            print("standin: before its run", file=sys.stderr, flush=True)
            time.sleep(float(env["STANDIN_BEFORE"]))
        home = paths.home(Path(__file__))
        names = values.get("names") or ([values["name"]] if values.get("name") else [])
        name = names[0] if names else "alpha"

        async def body(ctx):
            print(f"standin {{verb}}: hello", flush=True)
            ctx.job.emit("stage", IDENTITY, "provision", name=name)
            said = f"program {{printer.program()}} proxy {{env.get('HTTPS_PROXY', '')}} attended {{run.attended}}"
            ctx.job.emit("report", IDENTITY, said)
            if env.get("STANDIN_DONE"):
                ctx.job.emit("end", IDENTITY, "provisioned", outcome="succeeded")
                ctx.done(int(env["STANDIN_DONE"]))
            if env.get("STANDIN_LOST"):
                import json
                from claude_vm.ssh import runner

                at = json.loads(env["STANDIN_LOST"])
                made = runner.machine(
                    at["identity"], at["address"], at["account"], Path(at["control"]), known_hosts=Path(at["known"])
                )
                target = dataclasses.replace(made, routed_as="direct", routed_from=runner.decided_from(made))
                step = ["sh", "-c", "echo began; exit 255"]
                result = await runner.run(ctx.job, target, step, None, runner.LIMITS, dict(env))
                ctx.job.emit("end", IDENTITY, result.said, outcome="failed")
                return 1
            if env.get("STANDIN_SLEEP"):
                await asyncio.sleep(float(env["STANDIN_SLEEP"]))
            ctx.job.emit("end", IDENTITY, "provisioned", outcome="succeeded")
            return 0

        draft = runs.Draft(
            paths.jobs_dir(home), verb, f"standin {{verb}}", "pve", [IDENTITY], {{"kind": "terminal"}}, True,
            values=values, lock_machines=[("pve", each) for each in names], names={{IDENTITY: name}},
            logs=textlog.logs(home, run), detached_limit=float(env.get("STANDIN_LIMIT", runs.DETACHED_LIMIT)),
        )
        return runs.run(draft, body)

    return standing_in


for each in list(words.VERBS):
    words.VERBS[each] = dataclasses.replace(words.VERBS[each], handler=f"standin:{{each}}")
dispatch._load = lambda named: handler(named.partition(":")[2])
sys.exit(main.main([__file__, *sys.argv[1:]]))
"""
# A run through attached.run, its limit 3 s, in a Python of its own whose clocks a sleep moves on are moved ten hours on
# as its body begins (THROUGH_SLEEP, and the wall clock), never really slept: it says `woke` after a second awake, and
# only then is the monotonic clock, which stops while the computer sleeps, moved on by the limit. Its job's ID first.
ASLEEP = r"""
import asyncio, sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from claude_vm.runs import attached
from claude_vm.runs import job as jobs

attached.STOP_GRACE = 1
NAMES = ("CLOCK_REALTIME", "CLOCK_MONOTONIC", "CLOCK_MONOTONIC_RAW") if sys.platform == "darwin" else (
    "CLOCK_REALTIME", "CLOCK_BOOTTIME")
THROUGH_SLEEP = {getattr(time, name) for name in NAMES if hasattr(time, name)}
ahead, began, held = sys.argv[3] == "ahead", [], {}
wall, wall_ns, clock = time.time, time.time_ns, time.clock_gettime


def moved(which, now):
    if not began:
        return now
    return now + 36000.0 if ahead else held[which]


time.time = lambda: moved("wall", wall())
time.time_ns = lambda: int(moved("wall_ns", wall_ns() / 1e9) * 1e9)
time.clock_gettime = lambda which: moved(which, clock(which)) if which in THROUGH_SLEEP else clock(which)


async def body(ctx):
    held.update({"wall": wall(), "wall_ns": wall_ns() / 1e9, **{which: clock(which) for which in THROUGH_SLEEP}})
    began.append(True)
    start = time.monotonic()
    while time.monotonic() - start < 0.5:
        await asyncio.sleep(0.05)
    print("woke", flush=True)
    while time.monotonic() - start < 4:
        await asyncio.sleep(0.05)
    print("no limit came", flush=True)
    return 0


made = jobs.create(Path(sys.argv[2]), "deploy", "aw deploy alpha", None, [], {"kind": "detach"}, False)
print(made.id, flush=True)
sys.exit(attached.run(made, body, limit=1))
"""
# What a starter asked logind with, Ctrl-C'd while it asks: its run writes its pid and says it started.
ASKING = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
from claude_vm.runs import detached
sys.platform = "linux"
detached.CGROUP, detached.LOGIND = sys.argv[2], (sys.argv[3], sys.argv[4])
run = (
    "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid()))\n"
    "print('started 0123456789abcdef', flush=True); time.sleep(60)"
)
sys.exit(detached.detach([sys.executable, "-c", run, sys.argv[5]], dict(os.environ)))
"""
# busctl's stand-in: logind's answer as BUSCTL_ANSWER tells, only to the words of its one question, typed here as
# busctl takes them; else busctl's own refusal of a property it does not know.
BUSCTL = """#!/bin/sh
words="get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager"
[ "$*" = "$words KillUserProcesses" ] || { echo "Unknown property or interface." >&2; exit 1; }
case "$BUSCTL_ANSWER" in
hang) echo $$ > "$BUSCTL_PID"; exec sleep 30 ;;
missing) echo "Unknown property or interface." >&2; exit 1 ;;
error) echo "b true"; exit 1 ;;
*) echo "$BUSCTL_ANSWER" ;;
esac
"""
SCOPE = "0::/user.slice/user-1000.slice/session-4.scope\n"
# What reads a clock other than the loop's, or sets a timer on one, by its name (time's, datetime's, os's).
WALL_CLOCKS = {
    "time_ns",
    "clock_gettime",
    "clock_gettime_ns",
    "localtime",
    "gmtime",
    "ctime",
    "asctime",
    "utcnow",
    "today",
    "fromtimestamp",
    "timerfd_create",
    "timerfd_settime",
    "CLOCK_BOOTTIME",
    "CLOCK_REALTIME",
    "CLOCK_TAI",
}
# The words each verb the table marks changes is started detached with.
CHANGING = {
    "deploy": ["alpha"],
    "login": ["alpha"],
    "code": ["alpha"],
    "destroy": ["alpha"],
    "release": ["alpha"],
    "init": [],
    "install": [],
    "control": ["--address", "192.0.2.20/24", "--gateway", "192.0.2.1"],
}
# What a process that leaves its group starts, as ansible-core's task worker does: a grandchild in a session of its own,
# both pids written to the file it is given, then a sleep that never says it is under way.
LEAVES_ITS_GROUP = r"""
import subprocess, sys, time
left = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)
with open(sys.argv[1], "w") as pids:
    pids.write(f"{__import__('os').getpid()} {left.pid}")
time.sleep(120)
"""
# What a child of start_detached tells of itself, on its standard output.
PROBE = r"""
import json, os, sys
null, given, out, err = os.stat(os.devnull), os.fstat(0), os.fstat(1), os.fstat(2)
def is_open(fd):
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False
print(json.dumps({
    "session": os.getsid(0) == os.getpid(),
    "marker": os.environ.get("AGENT_WAREHOUSE_JOB"),
    "stdin": (given.st_rdev, given.st_ino) == (null.st_rdev, null.st_ino),
    "one pipe": (out.st_dev, out.st_ino) == (err.st_dev, err.st_ino),
    "open": [fd for fd in range(3, 256) if is_open(fd)],
}), flush=True)
"""


@dataclass
class Standin:
    """The stand-in program, the test's home and its jobs folder; and every process it started, to end."""

    program: Path
    home: Path
    jobs_dir: Path
    pids: Path
    started: list[subprocess.Popen] = field(default_factory=list)
    first_on_path: tuple[Path, ...] = ()

    def env(self, **given: str) -> dict[str, str]:
        return environment(self.home, {"STANDIN_PIDS": str(self.pids), **given}, self.first_on_path)

    def start(self, *words: str, **given: str) -> subprocess.Popen:
        """The program started with words, as a person starts aw, in a process group of its own."""
        process = subprocess.Popen(
            [sys.executable, "-I", str(self.program), *words],
            cwd=self.home,
            env=self.env(**given),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            process_group=0,
            preexec_fn=harness._default_signals,  # signal alone, safe beside xdist's thread
        )
        self.started.append(process)
        return process

    def run(self, *words: str, timeout: float = 120, **given: str) -> subprocess.CompletedProcess[str]:
        process = self.start(*words, **given)
        try:
            out, err = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            harness._end(process)
            pytest.fail(f"the starter of {words} did not end within {timeout} seconds")
        return subprocess.CompletedProcess(process.args, process.returncode, out, err)

    def detached(self, *words: str, **given: str) -> tuple[subprocess.CompletedProcess[str], jobs.Job]:
        """words started detached, the starter's end and the job it said."""
        ended = self.run(*words, "--detach", **given)
        assert ended.returncode == 0, ended
        job = jobs.find(self.jobs_dir, ended.stdout.splitlines()[0])
        assert job is not None, ended
        return ended, job

    def handled(self) -> dict[int, str]:
        """Each process a stand-in handler ran in, by its pid, with its verb."""
        return {int(path.name): path.read_text() for path in self.pids.iterdir()}


@pytest.fixture
def standin(home: Path, tmp_path: Path) -> Iterator[Standin]:
    """The stand-in program, beside a fleet's files in the test's home; every run it left ended with its tree."""
    fleet = paths.home(REPO)
    paths.fleet_dir(fleet).mkdir(parents=True)
    program = tmp_path / "bin" / "aw"
    program.parent.mkdir()
    program.write_text(STANDIN.format(lib=str(REPO / "lib"), identity=IDENTITY))
    pids = tmp_path / "pids"
    pids.mkdir()
    made = Standin(program, home, paths.jobs_dir(fleet), pids)
    try:
        yield made
    finally:
        for process in made.started:
            if process.poll() is None:
                harness._end(process)
            for stream in (process.stdout, process.stderr):
                if stream:
                    stream.close()
        for pid in made.handled():
            _gone(pid)


def _gone(pid: int) -> None:
    """pid ended with everything under it, where it still runs (claude_vm.proc, never its group alone)."""
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, 0)
        harness._processes().end(pid, signum=signal.SIGKILL)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _until(done, within: float = 60, what: str = "it") -> None:
    end = time.monotonic() + within
    while not done():
        if time.monotonic() > end:
            pytest.fail(f"{what} did not come within {within} seconds")
        time.sleep(0.1)


def _ended(job: jobs.Job, within: float = 60) -> dict:
    """The record of job once its run has ended, its lock free."""
    _until(lambda: not jobs.lock_held(job), within, f"the end of job {job.id}")
    return job.read()


def _said(stderr: str) -> list[str]:
    """What a starter said on standard error but the dispatch's line of which fleet it drives, the test's own home."""
    return [line for line in stderr.splitlines() if not line.startswith("aw drives the fleet in ")]


def _log(record: dict) -> str:
    return Path(record["log"]).read_text()


def _listed(standin: Standin) -> list[str]:
    return sorted(each.name for each in standin.jobs_dir.iterdir()) if standin.jobs_dir.exists() else []


# ---------------------------------------------------------------- the run ----


def test_a_detached_run_writes_its_record_its_text_log_and_its_exit_record(standin) -> None:
    ended, job = standin.detached("deploy", "alpha")
    record = _ended(job)
    assert jobs.state(job) == "succeeded"
    assert record["starter"] == {"kind": "detach"} and record["attached"] is False
    assert record["outcome"] == "succeeded" and record["exit"] == 0 and record["why"] == "done"
    assert record["machine_outcomes"][IDENTITY]["outcome"] == "succeeded"
    # No time it ends by: its limit counts time awake, and a clock of the day runs on through a sleep (X61's night leg).
    assert "deadline" not in record
    log = _log(record)
    assert Path(record["log"]).parent == paths.logs_dir(paths.home(REPO))
    # What the run printed, and what it emitted, are in its log: its output was pointed there once it was under way.
    assert "standin deploy: hello" in log, log
    assert f"job {job.id}: standin deploy" in log and " report alpha: program aw" in log, log
    assert " end: done" in log, log
    # Nothing of the run reached the starter once it was under way.
    assert "hello" not in ended.stdout + ended.stderr


def test_the_starter_returns_only_once_the_run_is_under_way_and_says_what_it_said_before(standin) -> None:
    began = time.monotonic()
    ended, job = standin.detached("deploy", "alpha", STANDIN_BEFORE="2", STANDIN_SLEEP="30")
    assert time.monotonic() - began >= 2
    assert _said(ended.stderr) == ["standin: before its run"], ended.stderr
    # Under way: its locks held, its log open, its record its own.
    assert jobs.state(job) == "running"
    record = job.read()
    assert Path(record["log"]).is_file() and record["locks"], record


def test_half_a_line_said_before_the_run_is_under_way_is_said_whole_and_never_hides_its_word(standin) -> None:
    # Review 99's finding 1: text with no newline on the shared pipe, then `started <id>`, read as one line, left the
    # starter waiting for a run already under way, and then killing it.
    ended, job = standin.detached("deploy", "alpha", STANDIN_HALF="standin: no newline", STANDIN_SLEEP="8")
    assert _said(ended.stderr) == ["standin: no newline"], ended.stderr
    assert jobs.state(job) == "running"
    assert _ended(job)["outcome"] == "succeeded"


def test_a_run_ended_by_a_signal_is_said_by_its_signal() -> None:
    said = (detached._how(3), detached._how(-9), detached._how(-15))
    assert said == ("exit 3", "killed by SIGKILL", "killed by SIGTERM")


def test_a_run_another_run_holds_the_machine_of_is_refused_by_the_starter_and_proceeds_once_it_has_ended(
    standin,
) -> None:
    _, first = standin.detached("deploy", "alpha", STANDIN_SLEEP="4")
    refused = standin.run("deploy", "alpha", "--detach")
    assert refused.returncode == EXITS["refused"] and refused.stdout == "", refused
    assert "alpha" in refused.stderr and first.id in refused.stderr, refused.stderr
    # A refusal leaves no job's folder: the holder's alone is there.
    assert _listed(standin) == [first.id]
    assert _ended(first)["outcome"] == "succeeded"
    _, second = standin.detached("deploy", "alpha")
    assert _ended(second)["outcome"] == "succeeded"


def test_a_run_that_ends_before_it_is_under_way_ends_the_starter_with_its_status_and_what_it_said(standin) -> None:
    sentence = "error: the stand-in refuses this run"
    refused = standin.run("deploy", "alpha", "--detach", STANDIN_REFUSE=sentence)
    assert (refused.returncode, refused.stdout, _said(refused.stderr)) == (EXITS["refused"], "", [sentence]), refused
    silent = standin.run("deploy", "alpha", "--detach", STANDIN_EXIT="3")
    assert (silent.returncode, _said(silent.stderr)) == (3, [detached.SILENT.format(how="exit 3")]), silent
    assert _listed(standin) == []


def test_a_step_whose_connection_was_lost_says_so_attached_and_detached_and_logs_says_it(standin) -> None:
    # A step on a stand-in machine whose command printed a line, then ended 255 with nothing said, as ssh ends where the
    # connection was lost across X61's sleeps.
    root = standin.home.parent
    machine = aw_machine.machine(root / "machines", "alpha")
    aw_machine.filed(machine)
    standin.first_on_path = (aw_machine.ssh_stand_in(root, [machine]),)
    at = {"identity": machine.identity, "address": machine.address, "account": machine.account}
    at.update(control=str(aw_machine.CONTROL), known=str(aw_machine.known_hosts(machine)))

    def lost(job_id: str) -> str:
        return runner.LOST.format(logs=printer.line("logs", {"job": job_id}, refused=True))

    at_a_terminal = standin.run("deploy", "alpha", STANDIN_LOST=json.dumps(at))
    assert at_a_terminal.returncode == 1, at_a_terminal
    (attached_id,) = _listed(standin)
    record = jobs.find(standin.jobs_dir, attached_id).read()
    assert record["machine_outcomes"].get(IDENTITY, {}).get("why") == lost(attached_id), (record, at_a_terminal)
    _, job = standin.detached("deploy", "alpha", STANDIN_LOST=json.dumps(at))
    record = _ended(job)
    assert record["machine_outcomes"][IDENTITY]["why"] == lost(job.id), record
    logs = run_aw("logs", job.id, home=standin.home, timeout=120)
    assert logs.returncode == 0 and lost(job.id) in logs.stdout, logs


def test_a_run_killed_with_sigkill_reads_lost(standin) -> None:
    _, job = standin.detached("deploy", "alpha", STANDIN_SLEEP="60")
    os.kill(job.read()["pid"], signal.SIGKILL)
    record = _ended(job)
    assert jobs.state(job) == "lost" and "outcome" not in record, record


def test_a_limit_of_two_seconds_ends_a_run_that_sleeps_failed_with_the_deadline_as_why(standin) -> None:
    began = time.monotonic()
    _, job = standin.detached("deploy", "alpha", STANDIN_LIMIT="2", STANDIN_SLEEP="60")
    record = _ended(job)
    assert time.monotonic() - began < 30
    assert jobs.state(job) == "failed" and record["exit"] == EXITS["failed"], record
    assert record["why"] == "the limit: run_detached_limit's 2 s came", record
    assert record["machine_outcomes"][IDENTITY]["outcome"] == "failed"
    assert "the run's limit of 2 s (run_detached_limit) came" in _log(record)


@pytest.mark.parametrize("clocks", ["ahead", "still"])
def test_the_limit_counts_time_awake_only(tmp_path, clocks) -> None:
    # Experiment 61 and review 310: the limit is the loop's, on the monotonic clock alone. Ten hours on every clock a
    # sleep moves on do not bring it (ahead), and it comes with those clocks held still (still), which no limit read
    # from them at any interval does. What a real sleep shows is X61's night leg's (docs: §16.8).
    (tmp_path / "jobs").mkdir()
    argv = [sys.executable, "-I", "-c", ASLEEP, str(REPO / "lib"), str(tmp_path / "jobs"), clocks]
    ran = subprocess.run(argv, capture_output=True, text=True, timeout=60, preexec_fn=harness._default_signals)
    job_id, *said = ran.stdout.splitlines()
    assert (ran.returncode, said) == (EXITS["failed"], ["woke"]), ran
    record = jobs.Job(tmp_path / "jobs" / job_id).read()
    assert (record["outcome"], record["why"]) == ("failed", attached.BY_LIMIT.format(limit="1 s")), record


def test_the_limit_s_one_timer_is_the_run_loop_s_call_later_on_the_monotonic_clock(monkeypatch) -> None:
    # Review 310: what a test without a real sleep cannot tell apart (a relative timer on CLOCK_BOOTTIME, which runs on
    # in a sleep), held by the source; the loop's clock is time.monotonic, which stops in a sleep on both systems.
    implementation = time.get_clock_info("monotonic").implementation
    asleep_stops = ("mach_absolute_time()", "clock_gettime(CLOCK_UPTIME_RAW)")
    assert implementation in (asleep_stops if sys.platform == "darwin" else ("clock_gettime(CLOCK_MONOTONIC)",))
    tree = ast.parse(Path(attached.__file__).read_text())
    timers = [
        ast.unparse(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and any(isinstance(arg, ast.Attribute) and arg.attr == "at_the_limit" for arg in node.args)
    ]
    assert timers == ["self.loop.call_later"]
    # Review 315: nor any other clock read in the module, the wall's through datetime among them.
    read = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            read += [alias.name for alias in node.names if alias.name.split(".")[0] in ("datetime", "time")]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in ("datetime", "time"):
            read.append(f"from {node.module}")
        elif isinstance(node, ast.Name) and node.id in ("__import__", "importlib", "datetime"):
            read.append(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in WALL_CLOCKS:
            read.append(ast.unparse(node))
        elif isinstance(node, ast.Attribute) and node.attr == "time" and ast.unparse(node.value) != "self.loop":
            read.append(ast.unparse(node))
    assert read == []
    monkeypatch.setattr(time, "monotonic", lambda: 1234.5)
    loop = asyncio.new_event_loop()
    try:
        assert loop.time() == 1234.5
    finally:
        loop.close()


def test_a_detached_run_ended_from_outside_says_so_in_words(standin) -> None:
    # Experiment 58's (2), with experiment 63's W6: an agents' server's run, its program started by its path, its
    # session's SIGHUP said as one from outside, and aw its program, as a terminal's run says it.
    server = "0123456789abcdef"
    given = {detached.SERVER: server, "AGENT_WAREHOUSE_STARTED_AS": str(standin.program)}
    _, job = standin.detached("deploy", "alpha", STANDIN_SLEEP="60", **given)
    os.kill(job.read()["pid"], signal.SIGHUP)
    record = _ended(job)
    why = attached.FROM_OUTSIDE.format(signal="SIGHUP")
    said = (record["outcome"], record["exit"], record["why"], record["starter"])
    assert said == ("cancelled", 129, why, {"kind": "mcp", "server": server}), record
    log = _log(record)
    assert f" end: {why} · " in log and " report alpha: program aw proxy " in log, log


def test_the_line_on_a_session_s_end_is_said_only_where_logind_ends_a_session_s_processes(
    tmp_path, monkeypatch
) -> None:
    # Experiment 58's (1): logind's answer and /proc/self/cgroup through their seams; never on another system.
    cgroup = tmp_path / "cgroup"
    monkeypatch.setattr(detached, "CGROUP", str(cgroup))
    scope = "0::/user.slice/user-1000.slice/session-4.scope\n"
    service = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/run.scope\n"
    ended = detached.AT_THE_SESSION_S_END
    cases = [
        (scope, "b true\n", ended),
        ("12:pids:/user.slice/session-c2.scope\n1:name=systemd:/user.slice/session-c2.scope\n", "b true", ended),
        (scope, "b false\n", None),
        (scope, "", None),
        (service, "b true\n", None),
    ]
    for text, answer, line in cases:
        cgroup.write_text(text)
        monkeypatch.setattr(detached, "_logind", lambda answer=answer: answer)
        assert detached.at_the_session_s_end("linux") == line, (text, answer)
    cgroup.write_text(scope)
    assert detached.at_the_session_s_end("darwin") is None
    cgroup.unlink()
    assert detached.at_the_session_s_end("linux") is None


def _busctl(tmp_path: Path, monkeypatch, answer: str) -> None:
    """busctl's stand-in first on the path, answering answer, and this process in a session's scope."""
    on = tmp_path / "busctl-bin"
    on.mkdir(exist_ok=True)
    (on / "busctl").write_text(BUSCTL)
    (on / "busctl").chmod(0o755)
    (tmp_path / "cgroup").write_text(SCOPE)
    monkeypatch.setattr(detached, "CGROUP", str(tmp_path / "cgroup"))
    monkeypatch.setenv("PATH", f"{on}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("BUSCTL_ANSWER", answer)


def test_logind_is_asked_for_kill_user_processes_in_busctl_s_own_words(tmp_path, monkeypatch) -> None:
    # Review 310: a misspelt question gets busctl's refusal, which says nothing, and fails the first case.
    said = {}
    for answer in ("b true", "b false", "missing"):
        _busctl(tmp_path, monkeypatch, answer)
        said[answer] = detached.at_the_session_s_end("linux")
    assert said == {"b true": detached.AT_THE_SESSION_S_END, "b false": None, "missing": None}


def test_busctl_s_error_says_nothing_and_a_busctl_that_does_not_answer_is_ended(tmp_path, monkeypatch) -> None:
    _busctl(tmp_path, monkeypatch, "error")
    assert detached.at_the_session_s_end("linux") is None
    _busctl(tmp_path, monkeypatch, "hang")
    monkeypatch.setenv("BUSCTL_PID", str(tmp_path / "busctl.pid"))
    monkeypatch.setattr(detached, "ASKED_WITHIN", 0.5)
    assert detached.at_the_session_s_end("linux") is None
    assert not _alive(int((tmp_path / "busctl.pid").read_text()))


def test_a_ctrl_c_while_logind_is_asked_starts_no_run_and_says_so(tmp_path) -> None:
    # Review 310's high: logind is asked before the run starts, so a Ctrl-C there ends no run that started and says
    # nothing of one; busctl is ended with the wait.
    (tmp_path / "cgroup").write_text(SCOPE)
    busctl = tmp_path / "busctl"
    busctl.write_text('#!/bin/sh\necho $$ > "$1"\nexec sleep 30\n')
    busctl.chmod(0o755)
    asked, ran = tmp_path / "asked", tmp_path / "ran"
    argv = [sys.executable, "-I", "-c", ASKING, str(REPO / "lib"), str(tmp_path / "cgroup"), str(busctl), str(asked)]
    starter = subprocess.Popen(
        [*argv, str(ran)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        preexec_fn=harness._default_signals,
    )
    try:
        _until(lambda: asked.exists() and asked.read_text().strip() != "", 20, "busctl's start")
        starter.send_signal(signal.SIGINT)
        out, err = starter.communicate(timeout=60)
    finally:
        if starter.poll() is None:
            harness._end(starter)
    assert (starter.returncode, out, err) == (EXITS["cancelled"], "", detached.NOT_STARTED + "\n")
    assert not ran.exists(), "a run was started"
    _until(lambda: not _alive(int(asked.read_text())), 20, "busctl's end")


def test_a_limit_that_comes_once_the_work_is_done_leaves_the_run_as_its_work_ended(standin) -> None:
    """Review 271, 1: a deploy whose golden template is still being built at its limit has every VM done."""
    _, job = standin.detached("deploy", "alpha", STANDIN_LIMIT="1", STANDIN_SLEEP="60", STANDIN_DONE="0")
    record = _ended(job)
    assert (record["outcome"], record["exit"], record["why"]) == ("succeeded", EXITS["done"], "done"), record
    assert record["machine_outcomes"][IDENTITY]["outcome"] == "succeeded"
    assert "the run's limit of 1 s (run_detached_limit) came" in _log(record)


def test_a_stop_asked_before_the_limit_stays_the_run_s_end_its_grace_cut_short_there(standin) -> None:
    began = time.monotonic()
    _, job = standin.detached("deploy", "alpha", STANDIN_LIMIT="3", STANDIN_SLEEP="60")
    # A cancel's SIGINT, while the run waits on its sleep and nothing forks.
    os.kill(job.read()["pid"], signal.SIGINT)
    record = _ended(job)
    assert time.monotonic() - began < 25, "the grace of 30 seconds was not cut short at the limit"
    assert (record["outcome"], record["why"]) == ("cancelled", "Ctrl-C"), record


def test_the_run_outlives_its_starter_and_a_closed_pseudo_terminal(standin) -> None:
    status, said = harness._at_a_pseudo_terminal(
        [sys.executable, "-I", str(standin.program), "deploy", "alpha", "--detach"],
        standin.home,
        standin.env(STANDIN_SLEEP="6"),
        timeout=120,
    )
    assert status == 0, said
    job_id = re.search(rb"^([0-9a-f]{16})\r?$", said, re.M)
    assert job_id is not None, said
    job = jobs.find(standin.jobs_dir, job_id.group(1).decode())
    assert job is not None
    # The starter has ended and its terminal is closed; the run goes on, and ends as it would have.
    assert jobs.state(job) == "running"
    assert _ended(job)["outcome"] == "succeeded"


def test_a_detached_run_s_log_is_followed_with_logs_follow(standin) -> None:
    _, job = standin.detached("deploy", "alpha", STANDIN_SLEEP="3")
    followed = run_aw("logs", job.id, "--follow", home=standin.home, timeout=120)
    assert followed.returncode == 0, followed
    assert "standin deploy: hello" in followed.stdout and "succeeded" in followed.stdout, followed.stdout


def test_the_two_lines_the_starter_prints_are_the_printer_s_and_parse_back_to_the_same_values(standin) -> None:
    ended, job = standin.detached("deploy", "alpha")
    follow, cancel = {"job": job.id, "follow": True}, {"job": job.id}
    assert ended.stdout.splitlines() == [
        job.id,
        printer.line("logs", follow, refused=False),
        printer.line("cancel", cancel, refused=False),
    ]
    for line, verb, values in zip(ended.stdout.splitlines()[1:], ("logs", "cancel"), (follow, cancel), strict=True):
        read = parse.read(shlex.split(line)[1:])
        assert (read.verb, read.values) == (verb, values)


@pytest.mark.parametrize("verb", sorted(CHANGING))
def test_each_verb_whose_run_is_a_job_runs_detached(standin, verb) -> None:
    assert set(CHANGING) == {each.name for each in VERBS.values() if each.changes}
    _, job = standin.detached(verb, *CHANGING[verb])
    record = _ended(job)
    assert (record["verb"], record["starter"], record["attached"]) == (verb, {"kind": "detach"}, False)
    assert record["outcome"] == "succeeded", record
    # The handler ran in the detached run alone, never in its starter.
    assert list(standin.handled().values()) == [verb]


@pytest.mark.parametrize("verb", sorted(each.name for each in VERBS.values() if not each.changes))
def test_detach_on_a_verb_whose_run_is_no_job_is_refused_before_anything_runs(standin, verb) -> None:
    refused = standin.run(verb, "--detach")
    assert (refused.returncode, refused.stderr) == (EXITS["refused"], checks.no_option(verb, "--detach") + "\n")
    assert standin.handled() == {} and _listed(standin) == []


def test_the_run_keeps_its_starter_s_environment_a_proxy_and_the_program_as_started_among_it(standin) -> None:
    proxy = "http://127.0.0.1:9"
    ended, job = standin.detached("deploy", "alpha", HTTPS_PROXY=proxy, AGENT_WAREHOUSE_STARTED_AS="./aw")
    assert ended.stdout.splitlines()[1].startswith("./aw logs "), ended.stdout
    assert f" report alpha: program ./aw proxy {proxy} attended False" in _log(_ended(job))


def test_attended_given_to_the_starter_reaches_the_run(standin) -> None:
    _, job = standin.detached("--attended=1", "deploy", "alpha")
    assert " attended True" in _log(_ended(job))


# ---------------------------------------------------------------- the starter's own ends ----


def test_a_run_not_under_way_in_time_is_ended_with_a_process_that_left_its_group(tmp_path) -> None:
    pids = tmp_path / "pids"
    out, err = io.StringIO(), io.StringIO()
    status = detached.detach(
        [sys.executable, "-I", "-c", LEAVES_ITS_GROUP, str(pids)], dict(os.environ), within=4, out=out, err=err
    )
    assert (status, out.getvalue()) == (EXITS["refused"], "")
    assert err.getvalue() == detached.LATE.format(within=4) + "\n"
    run, left = map(int, pids.read_text().split())
    try:
        _until(lambda: not _alive(run) and not _alive(left), 20, "the end of the run and of what left its group")
    finally:
        _gone(left)


def test_a_ctrl_c_of_the_starter_ends_a_run_not_yet_under_way(standin) -> None:
    starter = standin.start("deploy", "alpha", "--detach", STANDIN_BEFORE="60")
    assert starter.stderr is not None
    # Each line the starter says, till the run's own: the starter's wait is bounded (detached.STARTING), so this is.
    for _ in range(4):
        said = starter.stderr.readline()
        if not said or said.startswith("standin: "):
            break
    assert said == "standin: before its run\n"
    [run] = standin.handled()
    starter.send_signal(signal.SIGINT)
    assert starter.wait(timeout=60) == EXITS["cancelled"]
    assert starter.stderr.read() == detached.STOPPED + "\n"
    _until(lambda: not _alive(run), 20, "the end of the run")
    assert _listed(standin) == []


# ---------------------------------------------------------------- start_detached ----


def test_start_detached_s_child_is_unmarked_in_a_session_of_its_own_on_dev_null_with_one_pipe_for_both() -> None:
    reading, writing = os.pipe()
    try:
        try:
            process = children.start_detached(
                [sys.executable, "-I", "-c", PROBE], {**os.environ, children.MARKER: "0123456789abcdef"}, writing
            )
        finally:
            os.close(writing)
        said = b""
        while chunk := os.read(reading, 65536):
            said += chunk
    finally:
        os.close(reading)
    assert process.wait(timeout=60) == 0
    assert json.loads(said) == {"session": True, "marker": None, "stdin": True, "one pipe": True, "open": []}


def test_start_detached_hands_the_server_s_descriptor_alone_at_its_number(tmp_path) -> None:
    # Card I8: the agents' server's descriptor for the line with a sign-in's code, the one open past the streams.
    reading, writing = os.pipe()
    code_read, code_write = os.pipe()
    try:
        try:
            process = children.start_detached(
                [sys.executable, "-I", "-c", PROBE], dict(os.environ), writing, pass_fds=(code_write,)
            )
        finally:
            os.close(writing)
        said = b""
        while chunk := os.read(reading, 65536):
            said += chunk
    finally:
        for fd in (reading, code_read, code_write):
            os.close(fd)
    assert process.wait(timeout=60) == 0
    assert json.loads(said)["open"] == [code_write]


def test_start_detached_never_hands_a_lock(tmp_path) -> None:
    made = jobs.create(tmp_path / "jobs", "deploy", "x", None, [], {"kind": "terminal"}, True)
    try:
        [held] = [fd for fd, name in jobs.locks_held().items() if made.id in name]
        with pytest.raises(children.LockRefused, match="never handed a lock"):
            children.start_detached([sys.executable, "-I", "-c", "pass"], dict(os.environ), held)
        answer = os.open(os.devnull, os.O_WRONLY)
        try:
            with pytest.raises(children.LockRefused, match="never handed a lock"):
                children.start_detached(
                    [sys.executable, "-I", "-c", "pass"], dict(os.environ), answer, pass_fds=(held,)
                )
        finally:
            os.close(answer)
    finally:
        jobs.drop(made)


def test_the_limit_is_the_setting_s_minutes_and_its_default_the_setting_s() -> None:
    assert runs.DETACHED_LIMIT == registry.row("run_detached_limit").default * 60
    assert runs.Draft(Path("."), "deploy", "", None, [], {"kind": "terminal"}, True, values={}).detached_limit == (
        runs.DETACHED_LIMIT
    )
    assert (detached.limit_of(0), detached.limit_of(5)) == (0, 300)
    for wrong in (-1, True, "5", 1.5):
        with pytest.raises(ValueError, match="whole number of minutes"):
            detached.limit_of(wrong)
