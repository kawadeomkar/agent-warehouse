"""An agent's login handed GitHub's one-time code in the tool's result (card I8; docs/architecture/engine/3-cli.md, the
run tools, and engine/8-runs.md, the run).

The agents' server hands each run it starts the write end of a pipe whose read end it keeps (cli/mcp_runs.py's started,
AGENT_WAREHOUSE_MCP_CODE), the starter hands it on (runs/detached.py's handing), the run takes it (begin) and GitHub's
provider writes the line with the code on it alone (handed, login.providers): the server reads it once, at the wait,
into the result. Held in process: which descriptor a run takes, and a line the server's end no longer takes. Through
tools/aw-mcp over stdio, test_aw_mcp_jobs.py's stand-in aw with login the program's own, on F30's stand-in machines
against the fake Proxmox and the fake gh: the code and the page in the result, the pool the run's own host counts in
it, and the code's bytes in no file of the test's, the job's record, events and text log among them. Card I8a: in
process, the newest line of each job's own pipe shown at a wait that says its code was handed, every older one dropped,
none at any other wait, and why there is none where another server started the run; through an in-process server and
test_aw_mcp_jobs.py's stand-in aw, the read end of every run that has ended closed at a start and at a follow.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_aw_login
from aw_machine import SSH_FOLDER
from aw_signins import DEVICE_CODE
from harness import REPO
from test_aw_configure import _provisioned
from test_aw_mcp_jobs import CANCEL_WITHIN, STANDIN, Ctx, _call, _ended, _next, _said, _serve, _text, made_world

from claude_vm.cli import mcp_runs, mcp_serve
from claude_vm.engine import login, signin_github
from claude_vm.fleet import overrides, paths
from claude_vm.guest.signin import github as device
from claude_vm.mcp.server import Server
from claude_vm.runs import detached
from claude_vm.runs import job as jobs
from claude_vm.schema.words import Line

made = test_aw_login.made
SERVER = "0123456789abcdef"
LOGIN = 'if words.VERBS[each].changes and each != "login":'
REAL_LOGIN = STANDIN.replace("if words.VERBS[each].changes:", LOGIN)
STARTED_WITHIN = 120
HANDED = {"text": f"delta: GitHub's device flow waits for {device.WHERE['shown']}", "page": device.PAGE, "handed": True}


@pytest.fixture
def fresh(monkeypatch):
    """detached's state as a process that has not begun: no server, no descriptor."""
    for name, value in (("_RUNNING", False), ("_SERVER", None), ("_HANDED", None)):
        monkeypatch.setattr(detached, name, value)
    monkeypatch.delenv(detached.SERVER, raising=False)
    monkeypatch.delenv(detached.CODE, raising=False)


def _begun(monkeypatch, code: str, server: str | None = SERVER) -> int | None:
    if server is not None:
        monkeypatch.setenv(detached.SERVER, server)
    monkeypatch.setenv(detached.CODE, code)
    detached.begin()
    assert detached.CODE not in os.environ and detached.SERVER not in os.environ
    return detached._HANDED


def test_a_run_takes_the_server_s_descriptor_only_where_it_is_a_pipe_s_write_end_and_a_server_named_itself(
    fresh, monkeypatch, tmp_path
) -> None:
    """The write end of a pipe, named with a server's ID, is the run's, closed to its children and never blocking, and
    the line written on it arrives whole; a read end, a file, a closed descriptor, a standard stream, a number of
    another form, or no server named, none; a line its reader no longer takes is Unhanded."""
    assert mcp_runs.CODE == detached.CODE
    reading, writing = os.pipe()
    os.set_inheritable(writing, True)
    with open(tmp_path / "a-file", "w") as plain:
        closed, _ = os.pipe()
        os.close(closed)
        os.close(_)
        refused = [
            (str(reading), SERVER),
            (str(plain.fileno()), SERVER),
            (str(closed), SERVER),
            ("2", SERVER),
            (f"0{writing}", SERVER),
            (f"{writing}\n", SERVER),
            (str(writing), None),
            (str(writing), "a server"),
        ]
        for code, server in refused:
            assert _begun(monkeypatch, code, server) is None, (code, server)
            assert detached.handed() is None
        assert _begun(monkeypatch, str(writing)) == writing
    assert not os.get_inheritable(writing) and not os.get_blocking(writing)
    [github] = login.providers(signin_github.NAME, host=None, route=None)
    assert isinstance(github, signin_github.GitHub) and github.show is not None
    github.show("delta: enter the code at the page")
    assert os.read(reading, 4096) == b"delta: enter the code at the page\n"
    os.close(reading)
    with pytest.raises(detached.Unhanded, match="no one could be given its code"):
        github.show("delta: enter the code at the page")
    os.close(writing)


def _no_code_under(*roots: Path, besides: Path) -> list[str]:
    """Every file under roots, but besides's, that holds the code's bytes."""
    seen: set[Path] = set()
    found = []
    for root in roots:
        for path in root.rglob("*"):
            real = path.resolve()
            if real in seen or not path.is_file() or path.is_symlink() or besides in path.parents:
                continue
            seen.add(real)
            if DEVICE_CODE.encode() in path.read_bytes():
                found.append(str(path))
    return found


def test_an_agent_s_login_is_handed_the_stand_in_s_code_in_the_result_and_no_copy_of_it_on_disk(
    made, home, tmp_path
) -> None:
    """login(delta, only github) through the agents' server: the call returns at the device flow's wait with the code
    and the page, and the count of GitHub's ten over the run's own pool (echo, its other running machine); the record's
    wait names the code given and not the code; the run is cancelled, and no file of the test's holds the code."""
    vms = _provisioned(made, "delta", "echo")
    (_, delta), _ = vms["delta"], vms["echo"]
    (delta.home / ".config" / "gh" / "fake-approve-after").write_text("600")
    where = paths.home(REPO)
    overrides.set(where, "login_desktop", False, "pve", overrides.read(where, "pve").client.digest)
    with made_world(tmp_path, home, REAL_LOGIN) as world:
        assert REAL_LOGIN != STANDIN
        world.path = os.pathsep.join([str(made.root / SSH_FOLDER), world.path])

        async def script(client):
            waited = await _call(client, "login", {"names": ["delta"], "only": "github"}, STARTED_WITHIN)
            job = jobs.find(world.jobs_dir, _next(waited)[0])
            assert job is not None, _text(waited)
            waiting = job.read().get("waiting")
            return job, waited, waiting, await _call(client, "cancel", {"job": job.id}, CANCEL_WITHIN)

        job, waited, waiting, stopped = _serve(world, script)
        text = _text(waited)
        assert not waited.is_error and "waiting for the user in the browser (" in text, text
        assert f"delta: enter the code {DEVICE_CODE} at {device.PAGE} and authorise GitHub CLI there." in text, text
        assert "This is GitHub CLI sign-in 1 of the ten" in text, text
        assert "on the 1 other running machine of the fleet it could read" in text, text
        assert isinstance(waiting, dict) and "the code this run gave" in str(waiting.get("text")), waiting
        assert DEVICE_CODE not in str(waiting), waiting
        assert not stopped.is_error and ": cancelled" in _text(stopped), _text(stopped)
        record = _ended(job)
        assert record["outcome"] == "cancelled"
        log = Path(record["log"])
        assert log.is_file() and log.stat().st_size, record
        roots = (tmp_path, where.root, where.state, job.folder, log.parent)
        assert _no_code_under(*roots, besides=made.root) == []


def test_each_line_is_shown_at_its_own_job_s_wait_and_a_server_not_handed_the_code_says_why() -> None:
    """Review 254, 3 and 4: at a wait that says its code was handed, the newest line of its own job's pipe, every older
    one, whose wait ended unseen, read and dropped; at any other wait none; the read end closed once the run has closed
    its end; and where another server started the run, the wait says this one was not handed the code."""
    server = SimpleNamespace(backend=SimpleNamespace(handed={}, server_id=SERVER), head=lambda: "agent-warehouse")
    delta, echo = SimpleNamespace(id="1" * 16), SimpleNamespace(id="2" * 16)
    writing = {}
    for job in (delta, echo):
        server.backend.handed[job.id], writing[job.id] = os.pipe()
        os.set_blocking(server.backend.handed[job.id], False)
    os.write(writing[delta.id], b"delta: a code whose wait ended unseen\ndelta: the code\n")
    os.write(writing[echo.id], b"echo: its code\n")
    assert mcp_runs.handed_over(server, echo, HANDED) == "echo: its code"
    assert mcp_runs.handed_over(server, delta, HANDED) == "delta: the code"
    os.write(writing[delta.id], b"delta: another code whose wait ended unseen\n")
    assert mcp_runs.handed_over(server, delta, {"text": "delta: a page", "page": "https://example.com"}) == ""
    assert mcp_runs.handed_over(server, delta, HANDED) == ""
    os.close(writing[delta.id])
    assert mcp_runs.handed_over(server, delta, HANDED) == "" and delta.id not in server.backend.handed
    cancel = _said(Line("cancel", {"job": echo.id}))
    for starter, waiting, foreign in (
        ({"kind": "mcp", "server": "fedcba9876543210"}, HANDED, True),
        ({"kind": "mcp", "server": SERVER}, HANDED, False),
        ({"kind": "terminal"}, {**HANDED, "handed": False}, False),
    ):
        code = mcp_runs.handed_over(server, echo, HANDED)
        said = mcp_runs.waits(server, echo, {"starter": starter}, waiting, 0, code)
        assert ("was not handed the code" in said and cancel in said) is foreign, (starter, said)
    os.close(writing[echo.id])
    os.close(server.backend.handed.pop(echo.id))


def test_the_server_closes_the_read_end_of_every_run_that_has_ended_when_it_starts_or_follows_one(
    home, tmp_path
) -> None:
    """Review 254, 2: a run that ended with no call following it to its end, or whose job is gone, has its read end
    closed when this server next starts a run or follows one, and none is left once the run it follows, still held when
    the follow began, has ended."""
    with made_world(tmp_path, home) as world:
        registered, config, refusal = mcp_serve.configured(world.args())
        server = Server(config, refusal, world.env(), backend=mcp_serve.Program(registered))
        handed = server.backend.handed

        async def script() -> tuple[jobs.Job, set[str], str]:
            ctx = Ctx("41")
            alpha, bravo = (server.backend.command(server, "deploy", {"names": [name]}) for name in ("alpha", "bravo"))
            first, _ = await mcp_runs.started(server, "deploy", alpha, ctx)
            _ended(first)
            world.told("hold")
            second, _ = await mcp_runs.started(server, "deploy", bravo, ctx)
            kept = set(handed)
            for job_id in (first.id, "f" * 16):
                handed[job_id], writing = os.pipe()
                os.close(writing)
            followed = asyncio.create_task(mcp_runs.follow(server, ctx, second, 0, None))
            await asyncio.sleep(0.1)
            world.told("go")
            return second, kept, await followed

        second, kept, said = asyncio.run(asyncio.wait_for(script(), STARTED_WITHIN))
    assert kept == {second.id} and handed == {}, (kept, handed)
    assert "standin deploy bravo: succeeded" in said, said
