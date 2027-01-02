"""The agents' server's run tools over the program (lib/claude_vm/cli/mcp_runs.py; docs/architecture/engine/3-cli.md
§16.3): each starts aw <verb> --detach as a child, follows the job's record and text log, and returns when a page
waits.

test_mcp_jobs.py's cases and the run cases of test_mcp_server.py, carried against a stand-in aw (STANDIN: tools/aw's
own main, each changing verb's handler a scripted run through runs.run, host's a canned list, settings' --json read
of agents_vm_cap the program's own with the value canned, none, unless the control folder's settings.json is taken away
(every other settings the program's own), logs and cancel the program's own, a verb's own handler
ending, where its control file slow-<verb> is there, once it has said so (slow-<verb>-reached) and the control file
slow-<verb> names is there too; a scripted run made, where slow-start is there, once the file it names is there too,
after it tells the runs held to go where go-at-start is there and says a line on standard error where
say-at-start is, on the host run-host names, else pve, a deploy
keeping its names in its inputs as the engine's does), driven over stdio by the SDK's own client as Claude Code
drives it.
What the stand-in run does is told by files in the test's control folder, since a run's environment is the server's
allow list.

What it holds: a deploy returns its job's ID at the record's wait for the person, and job reads on from the offset it
returned to the run's end, its outcome, each machine's and NEXT STEPS; the run's starter is this server, by an ID no
child of the run carries and no read is given; the job outlives its call and its server, a second server lists it and
follows it from the offset, and refuses to cancel it; a run whose machine another holds is refused with the program's
sentence; job, cancel and jobs refuse a jobs store newer than the program reads; cancel stops a run this server started,
a worker it left under PID 1 among it; a terminal's job and another server's are refused by name; a SIGKILL reads lost;
a failed run's error stays under the result's limit; the log's last line is said at the run's end, and a line past the
most read at once cut; a person's stop of a call stops the run and any other end of it leaves it, in-process and over
stdio, where an Esc on a job call that follows a terminal's run leaves that run; the jobs said to be a terminal's or
another server's are made and held by a child of the test's (HOLDER); install, code, init and a deploy that names no VM
but configures each start a detached run; install and init ask in Claude Code's own prompt and run for no other client;
code's session is checked; a change to what the server runs is answered with a restart (test_aw_mcp_server.py); and
deploy's refusals and the branch guard come before anything runs.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import select
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import harness
import pytest
from aw_kit import environment
from harness import GIT_ENV, REPO
from test_aw_report import ACCOUNT, JOINED, MASKED

from claude_vm.cli import mcp_runs, mcp_serve
from claude_vm.fleet import paths
from claude_vm.fleet import record as fleet_record
from claude_vm.mcp import cancels
from claude_vm.mcp.results import LIMIT, NOTE
from claude_vm.mcp.server import Server
from claude_vm.runs import detached
from claude_vm.runs import job as jobs
from claude_vm.schema import printer, switches
from claude_vm.schema.patterns import full
from claude_vm.schema.words import Line

SERVER = REPO / "tools" / "mcp"
IDENTITY = "agent-warehouse-4c4c4544-0042-3510-8051-b4c04f4e4b33"
OTHER = "0123456789abcdef"
PAGE = "Approve this machine at the sign-in page the browser opened"
NEXT = "open it with the code tool"
ONE_HOST = {"hosts": [{"name": "lab", "current": True}], "where": {"unplaced": []}}
TWO_HOSTS = {
    "hosts": [{"name": "lab", "current": True}, {"name": "attic"}],
    "where": {"unplaced": ["alpha"]},
}
# How long one call may take: a cancel follows its run for up to mcp_runs.CANCEL_FOLLOWED, after aw cancel's own wait.
CALL_WITHIN = 30
# The client every session is but where a test names another: the one whose prompt for a gated tool was seen.
CLAUDE_CODE = ("claude-code", "2.1.319")
CANCEL_WITHIN = 90
FOLLOW = re.compile(r'job\(id="([0-9a-f]{16})", since=([0-9]+)\)')

STANDIN = r"""
import asyncio, contextlib, dataclasses, io, json, os, sys, time
sys.path.insert(0, @LIB@)
from pathlib import Path
from claude_vm import runs
from claude_vm.cli import dispatch, main
from claude_vm.fleet import paths
from claude_vm.runs import attached, children, textlog
from claude_vm.schema import words

# The run's grace, which a cancel of a body that never takes it waits out: short, as test_aw_cancel.py's GRACE (A45).
attached.STOP_GRACE = 3
IDENTITY = @IDENTITY@
SERVER = @SERVER@
FOLDER = @FOLDER@
CONTROL = Path(@CONTROL@)
ONE_HOST = @ONE_HOST@
ORPHAN = (
    "import signal, subprocess, sys, time\n"
    "signal.signal(signal.SIGINT, signal.SIG_DFL)\n"
    "left = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'], start_new_session=True)\n"
    "print(left.pid, flush=True)\n"
    "time.sleep(600)\n"
)


def note(kind, **said):
    with open(CONTROL / "runs" / f"{time.time_ns()}-{os.getpid()}.json", "w") as out:
        json.dump({"kind": kind, **said}, out)


# Where the control file slow is there: it says so (its name and -reached), then waits, two minutes at most, for the
# control file it names.
def held(slow):
    if slow.exists():
        (CONTROL / f"{slow.name}-reached").touch()
        until = CONTROL / slow.read_text().strip()
        end = time.monotonic() + 120
        while not until.exists() and time.monotonic() < end:
            time.sleep(0.05)


note("program", argv=sys.argv[1:], server=os.environ.get(SERVER), cwd=os.getcwd(), folder=os.environ.get(FOLDER))
# A run at a controller's client: it says its job there, as control/client/remote.py's DETACHED does, and ends.
if (CONTROL / "controlled").exists() and "--detach" in sys.argv[1:]:
    print((CONTROL / "controlled").read_text(), end="")
    sys.exit(0)


def handler(verb):
    def standing_in(run, **values):
        note("run", verb=verb, server=os.environ.get(SERVER), attended=run.attended, source=run.source)
        home = paths.home(Path(__file__))
        names = values.get("names") or ([values["name"]] if values.get("name") else [])
        name = names[0] if names else "alpha"

        async def body(ctx):
            print(f"standin {verb}: hello", flush=True)
            ctx.job.emit("stage", IDENTITY, "provision", name=name)
            if (CONTROL / "orphan").exists():
                worker = await children.start(
                    ctx.job,
                    [sys.executable, "-c", ORPHAN],
                    children.GROUP,
                    dict(os.environ),
                    asyncio.subprocess.DEVNULL,
                    asyncio.subprocess.PIPE,
                    asyncio.subprocess.DEVNULL,
                    children.PROGRAM,
                )
                (CONTROL / "orphan.pid").write_text((await worker.stdout.readline()).decode().strip())
            wait = CONTROL / "wait"
            if wait.exists():
                ctx.job.emit("waiting", IDENTITY, wait.read_text().strip(), page="tailscale")
            if wait.exists() or (CONTROL / "hold").exists():
                while not (CONTROL / "go").exists():
                    await asyncio.sleep(0.1)
            if wait.exists():
                ctx.job.emit("waiting", IDENTITY, "")
            ctx.job.emit("report", IDENTITY, "after the wait")
            if (CONTROL / "joined").exists():
                ctx.job.emit("report", IDENTITY, (CONTROL / "joined").read_text())
            if (CONTROL / "loud").exists():
                print("\n".join("a line the run said, " * 3 for _ in range(2000)), flush=True)
            ctx.job.emit("next", IDENTITY, @NEXT@, matter="code")
            failed = (CONTROL / "fail").exists()
            ctx.job.emit("end", IDENTITY, "provisioned", outcome="failed" if failed else "succeeded")
            return 1 if failed else 0

        on = (CONTROL / "run-host").read_text().strip() if (CONTROL / "run-host").exists() else "pve"
        if (CONTROL / "go-at-start").exists():
            (CONTROL / "go").touch()
        if (CONTROL / "say-at-start").exists():
            print("standin: said at its start\x1b[31m", file=sys.stderr, flush=True)
        if (CONTROL / "joined").exists():
            print((CONTROL / "joined").read_text(), file=sys.stderr, flush=True)
        held(CONTROL / "slow-start")
        draft = runs.Draft(
            paths.jobs_dir(home), verb, f"standin {verb} {name}", on, [IDENTITY], {"kind": "terminal"}, True,
            inputs={"names": list(names)} if verb == "deploy" else None, values=values,
            lock_machines=[(on, each) for each in names], names={IDENTITY: name},
            logs=textlog.logs(home, run),
        )
        return runs.run(draft, body)

    return standing_in


def host(run, **values):
    note("host", server=os.environ.get(SERVER))
    given = CONTROL / "host.json"
    print(given.read_text() if given.exists() else json.dumps(ONE_HOST))
    return 0


for each in list(words.VERBS):
    if words.VERBS[each].changes:
        words.VERBS[each] = dataclasses.replace(words.VERBS[each], handler=f"standin:{each}")
words.VERBS["host"] = dataclasses.replace(words.VERBS["host"], handler="standin:host")
real = dispatch._load


def settings(run, **values):
    found = real(words.VERBS["settings"].handler)
    if values.get("name") != "agents_vm_cap" or values.get("value") is not None or not values.get("json"):
        return found(run, **values)
    shown = io.StringIO()
    with contextlib.redirect_stdout(shown):
        done = found(run, **values)
    said = json.loads(shown.getvalue())
    for row in said.get("settings") or []:
        row["value"] = json.loads((CONTROL / "settings.json").read_text())["settings"][0]["value"]
    print(json.dumps(said))
    return done


def load(named):
    if named == "standin:host":
        return host
    if named == words.VERBS["settings"].handler and (CONTROL / "settings.json").exists():
        return settings
    if named.startswith("standin:"):
        return handler(named.partition(":")[2])
    found = real(named)
    slow = CONTROL / f"slow-{next((verb for verb, row in words.VERBS.items() if row.handler == named), '')}"
    if not slow.exists():
        return found

    def slowed(*args, **values):
        done = found(*args, **values)
        sys.stdout.flush()
        held(slow)
        return done

    return slowed


dispatch._load = load
sys.exit(main.main([__file__, *sys.argv[1:]]))
"""


# A job made and held by a process of its own, a terminal's run as the record says, in a session of its own so that a
# Ctrl-C that wrongly reaches it never reaches pytest: it says the job's ID, then holds the job until its input closes
# or a SIGINT ends it, which leaves the job lost.
HOLDER = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from claude_vm.runs import job as jobs
starter = json.loads(sys.argv[3])
made = jobs.create(Path(sys.argv[2]), "deploy", "aw deploy alpha", "pve", [], starter, starter["kind"] == "terminal")
print(made.id, flush=True)
sys.stdin.read()
"""


@dataclass
class World:
    root: Path
    home: Path
    checkout: Path
    program: Path
    control: Path
    jobs_dir: Path
    path: str

    def args(self) -> list[str]:
        """The command line aw mcp registers, the stand-in its program."""
        fleet = paths.home(REPO)
        return [
            f"--checkout={self.checkout}",
            f"--python={sys.executable}",
            f"--path={self.path}",
            f"--home={self.home}",
            f"--program={self.program}",
            f"--fleet-home={fleet.root}",
            f"--state={fleet.state}",
        ]

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        """The server's own environment: an interactive Claude Code session's, here, and extra."""
        own = {"HOME": str(self.home), "LANG": "C.UTF-8", "PATH": self.path, "CLAUDE_CODE_ENTRYPOINT": "cli"}
        return own | (extra or {})

    def notes(self, kind: str) -> list[dict]:
        """What the stand-in noted of each process of the kind, oldest first."""
        found = sorted((self.control / "runs").glob("*.json"), key=lambda path: int(path.name.split("-")[0]))
        return [said for said in (json.loads(path.read_text()) for path in found) if said["kind"] == kind]

    def told(self, *names: str) -> None:
        for name in names:
            (self.control / name).touch()


@pytest.fixture
def world(home: Path, tmp_path: Path):
    with made_world(tmp_path, home) as made:
        yield made


@contextlib.contextmanager
def made_world(tmp_path: Path, home: Path, standin: str = STANDIN) -> Iterator[World]:
    """A checkout on main, the control folder and the stand-in aw, standin's text; every run the test left ended after
    it (test_aw_mcp_confirm.py's adds a stand-in status)."""
    fleet = paths.home(REPO)
    paths.fleet_dir(fleet).mkdir(parents=True, exist_ok=True)
    checkout = tmp_path / "checkout"
    (checkout / "lib" / "claude_vm").mkdir(parents=True)
    (checkout / "justfile").write_text("# a checkout's justfile\n")
    (checkout / "lib" / "claude_vm" / "module.py").write_text("STATE = 1\n")
    env = {**os.environ, **GIT_ENV}
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "a checkout"]):
        subprocess.run(["git", *args], cwd=checkout, env=env, check=True, capture_output=True)
    control = tmp_path / "control"
    (control / "runs").mkdir(parents=True)
    (control / "settings.json").write_text(json.dumps({"settings": [{"name": "agents_vm_cap", "value": 0}]}))
    (tmp_path / "bin").mkdir()
    reached = tmp_path / "bin" / "reached"
    reached.write_text("#!/bin/sh\nexit 1\n")
    reached.chmod(0o755)
    program = tmp_path / "bin" / "aw"
    filled = {
        "@LIB@": repr(str(REPO / "lib")),
        "@IDENTITY@": repr(IDENTITY),
        "@SERVER@": repr(mcp_runs.SERVER),
        "@FOLDER@": repr(mcp_runs.FOLDER),
        "@CONTROL@": repr(str(control)),
        "@ONE_HOST@": repr(ONE_HOST),
        "@NEXT@": repr(NEXT),
    }
    text = standin
    for mark, value in filled.items():
        text = text.replace(mark, value)
    program.write_text(f"#!{sys.executable} -I\n{text}")
    program.chmod(0o755)
    made = World(tmp_path, home, checkout, program, control, paths.jobs_dir(fleet), environment(home)["PATH"])
    try:
        yield made
    finally:
        made.told("go")
        _left(made)


def _left(world: World) -> None:
    """Every run the test left, and every worker one left, ended with its tree."""
    end = time.monotonic() + 15
    listed = jobs.listed(world.jobs_dir) if world.jobs_dir.exists() else []
    while any(jobs.lock_held(job) for job in listed) and time.monotonic() < end:
        time.sleep(0.2)
    for job in listed:
        pid = job.read().get("pid")
        if jobs.lock_held(job) and isinstance(pid, int):
            _gone(pid)
    orphan = world.control / "orphan.pid"
    if orphan.exists() and orphan.read_text().strip().isdigit():
        _gone(int(orphan.read_text()))


@contextlib.contextmanager
def _held(world: World, starter: dict) -> Iterator[jobs.Job]:
    """A job of starter's, made and held by a child of the test's (HOLDER), never by the test's own process."""
    argv = [sys.executable, "-I", "-c", HOLDER, str(REPO / "lib"), str(world.jobs_dir), json.dumps(starter)]
    process = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
        preexec_fn=harness._default_signals,  # signal alone, safe beside xdist's thread
    )
    try:
        assert process.stdout is not None
        job = jobs.find(world.jobs_dir, process.stdout.readline().strip())
        assert job is not None
        yield job
    finally:
        if process.stdin:
            process.stdin.close()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            harness._end(process)
        if process.stdout:
            process.stdout.close()


class Raw:
    """The server over stdio, spoken to line by line as Claude Code speaks: a call, and its cancellation with the
    reason Claude Code gives, which no SDK client sends."""

    def __init__(self, world: World):
        self.process = subprocess.Popen(
            [sys.executable, "-I", str(SERVER), *world.args()],
            cwd=world.root,
            env=world.env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.asked = 0
        self.read = b""
        client = {"name": CLAUDE_CODE[0], "version": CLAUDE_CODE[1]}
        self.answer(self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client}))
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def send(self, message: dict) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()

    def ask(self, method: str, params: dict) -> int:
        self.asked += 1
        self.send({"jsonrpc": "2.0", "id": self.asked, "method": method, "params": params})
        return self.asked

    def call(self, name: str, arguments: dict) -> int:
        return self.ask("tools/call", {"name": name, "arguments": arguments})

    def cancel(self, request: int, reason: str) -> None:
        params = {"requestId": request, "reason": reason}
        self.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": params})

    def answer(self, request: int, within: float = CALL_WITHIN) -> dict:
        """The answer to request, read within seconds: a request that hangs fails the test, naming it."""
        assert self.process.stdout is not None
        end = time.monotonic() + within
        while True:
            line, found, rest = self.read.partition(b"\n")
            if found:
                self.read = rest
                message = json.loads(line)
                if message.get("id") == request:
                    return message
                continue
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.process.stdout], [], [], left)[0]:
                pytest.fail(f"request {request} was not answered within {within} s")
            more = os.read(self.process.stdout.fileno(), 65536)
            if not more:
                pytest.fail(f"the server ended before it answered request {request}")
            self.read += more

    def close(self) -> None:
        if self.process.stdin:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            harness._end(self.process)
        if self.process.stdout:
            self.process.stdout.close()


def _gone(pid: int) -> None:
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


def _listing(raw: Raw, job: jobs.Job) -> str:
    """The server's answer to jobs over raw, which lists job: it has read every line sent before."""
    listed = raw.answer(raw.call("jobs", {}))["result"]["content"][0]["text"]
    assert job.id in listed, listed
    return listed


def _cancels(world: World, raw: Raw) -> list[str]:
    """Each aw cancel the server over raw started, read once it has answered a later call (_listing), by which time a
    cancel it started is made: one still under the server, read first, and one the stand-in noted, which it does
    before it ends."""
    under = ",".join(str(pid) for pid in harness._processes().descendants(raw.process.pid))
    ps = ["ps", "-o", "args=", "-p", under]
    shown = subprocess.run(ps, capture_output=True, text=True, check=False).stdout if under else ""
    running = [line for line in shown.splitlines() if "cancel" in line.split()]
    return running + [" ".join(each["argv"]) for each in world.notes("program") if "cancel" in each["argv"]]


def _ended(job: jobs.Job, within: float = 60) -> dict:
    _until(lambda: not jobs.lock_held(job), within, f"the end of job {job.id}")
    return job.read()


async def _client(world: World, script, client: tuple[str, str], env: dict[str, str] | None):
    from mcp import Client, StdioServerParameters
    from mcp_types import Implementation

    args = ["-I", str(SERVER), *world.args()]
    params = StdioServerParameters(command=sys.executable, args=args, env=world.env(env))
    async with Client(params, client_info=Implementation(name=client[0], version=client[1])) as session:
        return await script(session)


def _serve(
    world: World, script, within: float = 170, client: tuple[str, str] = CLAUDE_CODE, env: dict[str, str] | None = None
):
    """script(client) against a server of its own, over one connection, which ends with it."""
    return asyncio.run(asyncio.wait_for(_client(world, script, client, env), within))


async def _call(client, name: str, arguments: dict, within: float = CALL_WITHIN):
    """One tool call, bounded: a call that hangs fails the test naming the call."""
    try:
        return await asyncio.wait_for(client.call_tool(name, arguments), within)
    except TimeoutError:
        pytest.fail(f"the call {name}({arguments}) did not answer within {within} s")


def _calls(world: World, *calls: tuple[str, dict], env: dict[str, str] | None = None) -> list:
    async def script(client):
        return [await _call(client, name, arguments) for name, arguments in calls]

    return _serve(world, script, env=env)


def _text(result) -> str:
    return "".join(part.text for part in result.content if getattr(part, "text", None))


def _next(result) -> tuple[str, int]:
    """The job a result names and the offset it says to follow it from."""
    found = FOLLOW.search(_text(result))
    assert found, _text(result)
    return found[1], int(found[2])


def _said(line: Line) -> str:
    return printer.said("{line}", {"line": line})


class Ctx:
    """What a tool's body reads of the SDK's Context: its request's ID, and its progress, kept."""

    def __init__(self, request_id: str):
        self.request_id = request_id
        self.progress: list[str] = []

    async def report_progress(self, progress: float, total: float | None = None, message: str | None = None) -> None:
        self.progress.append(message or "")


def test_a_deploy_returns_at_the_record_s_wait_and_job_reads_on_to_the_end(world) -> None:
    (world.control / "wait").write_text(PAGE + "\n")
    (world.control / "joined").write_text(JOINED)
    world.told("say-at-start")
    progress: list[str] = []

    async def heard(_done: float, _of: float | None, message: str | None) -> None:
        progress.append(message or "")

    async def script(client):
        waited = await _call(client, "deploy", {"names": ["alpha"]})
        world.told("go")
        job_id, since = _next(waited)
        return waited, await client.call_tool("job", {"id": job_id, "since": since}, progress_callback=heard)

    waited, ended = _serve(world, script)
    text = _text(waited)
    assert not waited.is_error, text
    assert "waiting for the user in the browser (alpha)" in text and PAGE in text, text
    # Review 310's medium: what the starter said before the run was under way (§16.8's session line), made plain.
    assert text.index("\nstandin: said at its start\n") < text.index(PAGE), text
    job_id, _ = _next(waited)
    job = jobs.find(world.jobs_dir, job_id)
    assert job is not None
    record = _ended(job)
    starter = record["starter"]
    assert starter["kind"] == "mcp" and full("job_id", starter["server"]), record
    said = _text(ended)
    assert not ended.is_error, said
    assert "standin deploy alpha: succeeded" in said and f"job {job_id}" in said, said
    assert "alpha: succeeded" in said and "after the wait" in said and f"NEXT STEPS\n  {NEXT}" in said, said
    # Card L11: the tailnet's account is in the run's log, and in nothing the agent is handed.
    assert MASKED in text and MASKED in said and any(MASKED in line for line in progress), (text, said, progress)
    assert ACCOUNT in Path(record["log"]).read_text() and ACCOUNT not in f"{text}{said}{progress}"
    # The wait and what came before it were the first call's, and are not said again.
    assert PAGE not in said and "hello" not in said, said
    (started,) = [each for each in world.notes("program") if "--detach" in each["argv"]]
    assert started["server"] == starter["server"] and "deploy" in started["argv"], started
    (run,) = world.notes("run")
    assert run["server"] is None and run["attended"] is True, run
    assert [each["server"] for each in world.notes("host")] == [None]


def test_a_run_whose_machine_another_run_holds_is_refused_with_the_program_s_sentence(world) -> None:
    # Review 119, 1: the starter's refusal, said whole, naming the run that holds the machine.
    world.told("hold")

    async def script(client):
        first = await _call(client, "deploy", {"names": ["alpha"], "wait_seconds": 2})
        return first, await _call(client, "deploy", {"names": ["alpha"]})

    first, second = _serve(world, script)
    job_id, _ = _next(first)
    text = _text(second)
    said = printer.line("deploy", {}, refused=True, host_flag="")
    assert second.is_error and f"{said}: exit 1, no run" in text and f"held by job {job_id}" in text, text


def test_a_job_outlives_its_call_and_its_server_and_a_second_server_follows_it_from_its_offset(world) -> None:
    world.told("hold")
    (first,) = _calls(world, ("deploy", {"names": ["alpha"], "wait_seconds": 2}))
    assert not first.is_error and "still running" in _text(first), _text(first)
    job_id, since = _next(first)
    job = jobs.find(world.jobs_dir, job_id)
    assert job is not None and jobs.state(job) == "running"

    async def second(client):
        listed = await _call(client, "jobs", {})
        refused = await _call(client, "cancel", {"job": job_id})
        held = jobs.state(job)
        world.told("go")
        return listed, refused, held, await _call(client, "job", {"id": job_id, "since": since})

    listed, refused, held, ended = _serve(world, second)
    assert job_id in _text(listed) and "running" in _text(listed), _text(listed)
    text = _text(refused)
    assert refused.is_error and "by another agents' server" in text, text
    assert _said(Line("cancel", {"job": job_id})) in text and held == "running"
    said = _text(ended)
    assert not ended.is_error and "succeeded" in said and "after the wait" in said and "hello" not in said, said


def test_cancel_stops_a_run_this_server_started_and_the_worker_it_left_under_pid_1(world) -> None:
    world.told("hold", "orphan")

    async def script(client):
        started = await _call(client, "deploy", {"names": ["alpha"], "wait_seconds": 2})
        for _ in range(200):
            if (world.control / "orphan.pid").exists():
                break
            await asyncio.sleep(0.1)
        return started, await _call(client, "cancel", {"job": _next(started)[0]}, CANCEL_WITHIN)

    started, stopped = _serve(world, script)
    job = jobs.find(world.jobs_dir, _next(started)[0])
    assert job is not None
    left = int((world.control / "orphan.pid").read_text())
    text = _text(stopped)
    assert not stopped.is_error and ": cancelled" in text, text
    assert _ended(job)["outcome"] == "cancelled"
    _until(lambda: not _alive(left), 60, f"the end of the worker {left}")


def test_cancel_refuses_a_terminal_s_job_and_another_server_s_by_name(world) -> None:
    starters = ({"kind": "terminal"}, {"kind": "detach"}, {"kind": "mcp", "server": OTHER})
    with contextlib.ExitStack() as held:
        made = [held.enter_context(_held(world, starter)) for starter in starters]
        results = _calls(world, *[("cancel", {"job": job.id}) for job in made], ("cancel", {"job": "nothing"}))
        # Experiment 63's W5: another server's job may be this server's own from before it restarted.
        another = "by another agents' server, or by this one before it restarted"
        refused = zip(made, results[:3], ("at a terminal", "at a terminal", another), strict=True)
        for job, result, by in refused:
            text = _text(result)
            assert result.is_error and f"job {job.id} was started {by}" in text, text
            assert _said(Line("cancel", {"job": job.id})) in text, text
            assert jobs.state(job) == "running"
        assert results[-1].is_error and "is no job" in _text(results[-1]), _text(results[-1])
        assert not any("cancel" in each["argv"] for each in world.notes("program"))


def test_job_cancel_and_jobs_read_no_jobs_store_newer_than_the_program_reads(world) -> None:
    newer = fleet_record.FleetRecord(1, str(uuid.uuid4()), {**fleet_record.KNOWN, "jobs": 2})
    fleet_record.write(paths.home(REPO), newer)
    with _held(world, {"kind": "mcp", "server": OTHER}) as made:
        results = _calls(world, ("job", {"id": made.id}), ("cancel", {"job": made.id}), ("jobs", {}))
    for result in results:
        assert result.is_error and "its jobs in format 2" in _text(result), _text(result)


def test_a_failed_run_s_error_stays_under_the_limit_with_the_sdk_s_words_before_it(world) -> None:
    # Review 119, 4: the SDK puts "Error executing tool deploy: " before an error's text.
    world.told("loud", "fail", "say-at-start")
    (result,) = _calls(world, ("deploy", {"names": ["alpha"]}))
    text = _text(result)
    assert result.is_error and ": failed" in text and "characters cut from the middle" in text, text[:2000]
    # Review 315: what the starter said (§16.8's session line) reaches an error as a result.
    assert "\nstandin: said at its start\n" in text, text[:2000]
    assert len(text) <= LIMIT and text.endswith(NOTE), len(text)


def test_a_run_killed_with_sigkill_reads_lost(world) -> None:
    world.told("hold")
    (first,) = _calls(world, ("deploy", {"names": ["alpha"], "wait_seconds": 2}))
    job = jobs.find(world.jobs_dir, _next(first)[0])
    assert job is not None
    os.kill(job.read()["pid"], signal.SIGKILL)
    _ended(job)
    (result,) = _calls(world, ("job", {"id": job.id}))
    text = _text(result)
    assert result.is_error and ": lost" in text and "without saying how" in text, text


def test_an_esc_over_stdio_ends_the_run_this_server_started(world) -> None:
    # Review 119, 3 (p4): the reason reaches the tool through the server's stdin tee, and the stop is aw cancel's.
    world.told("hold")
    raw = Raw(world)
    try:
        request = raw.call("deploy", {"names": ["alpha"]})
        _until(lambda: world.jobs_dir.exists() and bool(jobs.listed(world.jobs_dir)), 30, "the run's job")
        (job,) = jobs.listed(world.jobs_dir)
        _until(lambda: bool(world.notes("run")) and bool(job.read().get("log")), 30, "the run under way")
        _listing(raw, job)
        raw.cancel(request, "AbortError: user-cancel")
        assert _ended(job, 90)["outcome"] == "cancelled"
    finally:
        raw.close()


def test_an_esc_on_a_job_call_that_follows_a_terminal_s_run_leaves_it(world) -> None:
    # Review 119, 3 (p3): only this server's own run is stopped; the terminal's job is held by a child of the test.
    with _held(world, {"kind": "terminal"}) as job:
        raw = Raw(world)
        try:
            request = raw.call("job", {"id": job.id})
            _listing(raw, job)
            raw.cancel(request, "AbortError: user-cancel")
            _listing(raw, job)
            assert jobs.state(job) == "running" and _cancels(world, raw) == []
        finally:
            raw.close()


def test_a_person_s_stop_of_a_call_ends_the_run_and_any_other_end_of_it_leaves_it(world, monkeypatch) -> None:
    world.told("hold")
    registered, config, refusal = mcp_serve.configured(world.args())
    server = Server(config, refusal, world.env(), backend=mcp_serve.Program(registered))
    argv = server.backend.command(server, "deploy", {"names": ["alpha"]})
    stopped: list[str] = []
    stop = mcp_runs.stop

    def stopping(server: Server, job: jobs.Job) -> None:
        stopped.append(job.id)
        stop(server, job)

    monkeypatch.setattr(mcp_runs, "stop", stopping)

    async def script() -> tuple[jobs.Job, list[str], list[list[str]]]:
        ctx = Ctx("41")
        job, _ = await mcp_runs.started(server, "deploy", argv, ctx)
        states, stops = [], []
        for reason in ("SdkError: Request timed out", "AbortError: user-cancel"):
            heard = len(ctx.progress)
            followed = asyncio.create_task(mcp_runs.follow(server, ctx, job, 0, None))
            while len(ctx.progress) == heard:
                await asyncio.sleep(0.05)
            params = {"requestId": ctx.request_id, "reason": reason}
            cancels.note(json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": params}).encode())
            followed.cancel()
            with pytest.raises(asyncio.CancelledError):
                await followed
            states.append(jobs.state(job) or "")
            stops.append(list(stopped))
        return job, states, stops

    job, states, stops = asyncio.run(asyncio.wait_for(script(), 120))
    assert states[0] == "running" and stops == [[], [job.id]], (states, stops)
    assert _ended(job)["outcome"] == "cancelled"


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [("install", {}), ("code", {"name": "alpha"}), ("init", {}), ("deploy", {"only": "configure"})],
)
def test_install_code_init_and_a_nameless_configure_each_start_a_detached_run(world, tool, arguments) -> None:
    (result,) = _calls(world, (tool, arguments))
    text = _text(result)
    assert not result.is_error and ": succeeded" in text, text
    job = jobs.find(world.jobs_dir, re.findall(r"job ([0-9a-f]{16})", text)[-1])
    assert job is not None
    record = _ended(job)
    assert record["verb"] == tool and record["starter"]["kind"] == "mcp", record
    assert [each["verb"] for each in world.notes("run")] == [tool]


def test_a_run_asked_of_a_controller_answers_what_its_client_said_of_its_job_there(world) -> None:
    """Card L30a: at a controller's client a run's aw says its job on the controller and ends, and no folder here holds
    that job: the tool answers what it said, never "no run" (test_control_agents_server.py holds the sentence)."""
    said = "Job 0123456789abcdef runs on the controller c0. Follow it: aw logs 0123456789abcdef --follow\n"
    (world.control / "controlled").write_text(f"{said}{JOINED}\n")
    (result,) = _calls(world, ("code", {"name": "alpha"}))
    text = _text(result)
    assert not result.is_error and "Job 0123456789abcdef runs on the controller c0." in text, text
    assert MASKED in text, text
    assert world.notes("run") == [] and jobs.find(world.jobs_dir, "0123456789abcdef") is None


def test_a_create_by_an_agent_device_s_server_asks_no_host_document_and_keeps_the_host_as_given(
    world, monkeypatch
) -> None:
    """Review 590's H1: with an agent device registered (a controller's client), deploy asks no aw host --json, which
    only a computer's files answer: the run goes with the host as given, the controller saying which it reaches."""
    monkeypatch.setattr(World, "args", lambda self, given=World.args: [*given(self), "--device=agent0a1b2c3d"])
    said = "Job 0123456789abcdef runs on the controller c0. Follow it: aw logs 0123456789abcdef --follow\n"
    (world.control / "controlled").write_text(said)
    (result,) = _calls(world, ("deploy", {"names": ["alpha"]}))
    text = _text(result)
    argvs = [note["argv"] for note in world.notes("program")]
    assert not result.is_error and "Job 0123456789abcdef runs on the controller c0." in text, text
    assert not [argv for argv in argvs if "host" in argv] and any("deploy" in argv for argv in argvs), argvs
    assert "--host" not in next(argv for argv in argvs if "deploy" in argv)


@pytest.mark.parametrize(
    ("client", "said"), [(("claude-ai", "1.0"), "claude-ai 1.0"), (("claude-code", "2.1.308"), "claude-code 2.1.308")]
)
def test_install_and_init_ask_in_claude_code_s_own_prompt_and_run_for_no_other_client(world, client, said) -> None:
    # Review 119, 2: today's gate (test_mcp_jobs.py), carried; I4 builds on it.
    asked = {"install": {}, "init": {"host": "attic"}}

    async def script(session):
        listed = {tool.name: tool for tool in (await session.list_tools()).tools}
        return listed, [await _call(session, tool, given) for tool, given in asked.items()]

    listed, results = _serve(world, script, client=client)
    for tool, result in zip(("install", "init"), results, strict=True):
        assert (listed[tool].meta or {}).get("anthropic/requiresUserInteraction") is True, tool
        text = _text(result)
        line = printer.line(tool, {}, refused=True, host_flag=asked[tool].get("host", ""))
        assert result.is_error and f"this client is {said}" in text, text
        assert text.endswith(f"Ask the user to run it at a terminal: {line}"), text
    assert not (listed["deploy"].meta or {}).get("anthropic/requiresUserInteraction")
    assert world.notes("program") == []


def test_code_s_session_is_a_transcript_of_the_calling_project_written_just_now(world) -> None:
    # Review 119, 2: today's session check (mcp/server.py's session_refusal) before code starts anything.
    project = world.root / "project"
    stale, missing = str(uuid.uuid4()), str(uuid.uuid4())
    folder = world.home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(project))
    transcript = folder / f"{stale}.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text("{}\n")
    long_ago = time.time() - 600
    os.utime(transcript, (long_ago, long_ago))
    calls = [("code", {"name": "alpha", "session": stale}), ("code", {"name": "alpha", "session": missing})]
    old, none = _calls(world, *calls, env={"CLAUDE_PROJECT_DIR": str(project)})
    assert old.is_error and "has not been written to in the last minute" in _text(old), _text(old)
    assert none.is_error and "is no conversation of this project's" in _text(none), _text(none)
    assert world.notes("program") == []


def test_every_child_starts_in_the_checkout_and_deploy_and_code_carry_from_the_session_s_folder_named_to_them(
    world, tmp_path_factory
) -> None:
    # main's 428e1a00, carried over the program: the run's source is the session's folder, as at a terminal, and a
    # folder whose name opens a template is carried as any other (the owner's answer of 2026-12-06); the child starts
    # in the checkout, so the launcher takes the server's python3 (review 356's H1). The session's folder is outside
    # the stand-in's checkout, the world's folder.
    project = tmp_path_factory.mktemp("session") / "{{ 6 * 7 }}"
    project.mkdir()
    subprocess.run(["git", "init", "-q", str(project)], env={**os.environ, **GIT_ENV}, check=True, capture_output=True)
    calls = [("code", {"name": "alpha", "project": "demo"}), ("deploy", {"names": ["alpha"], "project": "demo"})]
    calls.append(("login", {"names": ["alpha"]}))
    results = _calls(world, *calls, env={"CLAUDE_PROJECT_DIR": str(project)})
    assert [result.is_error for result in results] == [False] * 3, [_text(result) for result in results]
    real, checkout = os.path.realpath(project), os.path.realpath(world.checkout)
    starters = [(note["cwd"], note["folder"]) for note in world.notes("program") if "--detach" in note["argv"]]
    assert starters == [(checkout, str(project))] * 2 + [(checkout, None)], starters
    assert [(note["verb"], note["source"]) for note in world.notes("run")] == [
        ("code", [real, "elsewhere"]),
        ("deploy", [real, "elsewhere"]),
        ("login", None),
    ]


def test_deploy_and_code_take_the_switch_off_list_for_one_run_and_refuse_any_other_set_before_anything_runs(
    world,
) -> None:
    """An agent switches a setting off for one run with no dialog, by deploy's or code's set, each entry one word of
    aw's line; a setting off the list, or one of it at another value, its default or false spelled otherwise
    among them, is refused naming the list, and vpn=none, for a VM a deploy creates, by code, saying so; and nothing
    starts."""
    refused = _calls(
        world,
        ("deploy", {"names": ["alpha"], "set": ["vm_cores=4"]}),
        ("deploy", {"names": ["alpha"], "set": ["claude_memory_sync=false", "deploy_code=true"]}),
        ("code", {"name": "alpha", "set": ["repo_sync=no"]}),
        ("code", {"name": "alpha", "set": ["vpn=none"]}),
    )
    assert refused[-1].is_error and "set vpn=none is deploy's alone" in _text(refused[-1]), _text(refused[-1])
    for result in refused[:-1]:
        assert result.is_error and switches.LISTED in _text(result), _text(result)
    assert not any("--detach" in each["argv"] for each in world.notes("program"))
    words = ["claude_memory_sync=false", "deploy_sign_in=false"]
    started = _calls(
        world,
        ("deploy", {"names": ["alpha"], "set": words}),
        ("code", {"name": "alpha", "set": words}),
        ("deploy", {"names": ["scratch"], "set": ["vpn=none"]}),
    )
    assert not any(result.is_error for result in started), [_text(result) for result in started]
    for note in [each for each in world.notes("program") if "--detach" in each["argv"]]:
        argv = note["argv"]
        given = [argv[at + 1] for at, word in enumerate(argv) if word == "--set"]
        assert given == (["vpn=none"] if "scratch" in argv else words), argv


def test_install_is_refused_where_python3_on_the_path_aw_mcp_recorded_is_a_virtualenv_of_another(world) -> None:
    # Review 327's M8, through the tool: nothing starts.
    folder = world.root / "another-project" / ".venv"
    (folder / "bin").mkdir(parents=True)
    (folder / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (folder / "bin" / "python3").write_text("#!/bin/sh\nexit 1\n")
    (folder / "bin" / "python3").chmod(0o755)
    world.path = f"{folder / 'bin'}{os.pathsep}{world.path}"
    (result,) = _calls(world, ("install", {}))
    assert result.is_error and f"recorded is {folder}'s, a virtualenv other than" in _text(result), _text(result)
    assert world.notes("program") == []


def test_deploy_s_refusals_and_the_branch_guard_come_before_anything_runs(world) -> None:
    (world.control / "host.json").write_text(json.dumps(TWO_HOSTS))
    calls = [("deploy", {}), ("deploy", {"host": "attic"}), ("deploy", {"names": ["alpha"]})]
    nameless, hosted, unplaced = _calls(world, *calls)
    lines = [Line("deploy", {}, host_flag=""), Line("deploy", {}, host_flag="attic")]
    for result, line in zip((nameless, hosted), lines, strict=True):
        assert result.is_error and f"at a terminal, {_said(line)} makes it." in _text(result), _text(result)
    uses = f"at a terminal, {_said(Line('deploy', {'names': ['alpha']}, host_flag=''))} uses it."
    assert unplaced.is_error and "more than one Proxmox host" in _text(unplaced) and uses in _text(unplaced)
    env = {**os.environ, **GIT_ENV}
    subprocess.run(["git", "checkout", "-q", "-b", "side"], cwd=world.checkout, env=env, check=True)
    # Review 527, low 3: release's and destroy's guard too, before their dialog.
    steps = ("login", {"names": ["alpha"]}), ("release", {"name": "pi"}), ("destroy", {"names": ["alpha"]})
    for branched in _calls(world, *steps):
        text = _text(branched)
        assert branched.is_error and "on side at" in text and _said(Line("mcp", {"any_branch": True})) in text, text
    assert world.notes("run") == []
    assert not any("--detach" in each["argv"] for each in world.notes("program"))


def test_the_log_s_last_line_is_said_at_the_end_and_a_line_past_most_is_cut(tmp_path, monkeypatch) -> None:
    # Review 119, Later 1: a last line with no newline, and a line longer than the most read at once.
    monkeypatch.setattr(mcp_runs, "MOST", 16)
    log = tmp_path / "run.log"
    record = {"log": str(log)}
    log.write_bytes(b"first\nTAIL-NO-NEWLINE")
    assert mcp_runs.logged(record, 0) == ("first\n", 6)
    assert mcp_runs.logged(record, 6) == ("", 6)
    assert mcp_runs.logged(record, 6, ended=True) == ("TAIL-NO-NEWLINE\n", 21)
    log.write_bytes(b"x" * 40 + b"\nafter\n")
    assert mcp_runs.logged(record, 0) == ("x" * 16 + "\n", 16)
    assert mcp_runs.logged(record, 32) == ("x" * 8 + "\nafter\n", 47)


def test_the_server_s_variable_and_its_jobs_are_the_detached_run_s_own(monkeypatch) -> None:
    assert mcp_runs.SERVER == detached.SERVER and mcp_runs.FOLDER == detached.FOLDER and mcp_runs.JOBS == paths.JOBS
    monkeypatch.setattr(detached, "_RUNNING", False)
    monkeypatch.setattr(detached, "_SERVER", None)
    for given, starter in (
        (OTHER, {"kind": "mcp", "server": OTHER}),
        ("a server", {"kind": "detach"}),
        (f"{OTHER}\n", {"kind": "detach"}),
    ):
        monkeypatch.setenv(detached.SERVER, given)
        detached.begin()
        assert detached.SERVER not in os.environ and detached.starter() == starter, given
    detached.begin()
    assert detached.starter() == {"kind": "detach"}
