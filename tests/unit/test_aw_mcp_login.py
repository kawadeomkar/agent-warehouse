"""An agent's login handed GitHub's one-time code in the tool's result (card I8; docs/architecture/engine/3-cli.md, the
run tools, and engine/8-runs.md, the run).

The agents' server hands each run it starts the write end of a pipe whose read end it keeps (cli/mcp_runs.py's started,
AGENT_WAREHOUSE_MCP_CODE), the starter hands it on (runs/detached.py's handing), the run takes it (begin) and GitHub's
provider writes the line with the code on it alone (handed, login.providers): the server reads it once, at the wait,
into the result. Held in process: which descriptor a run takes, and a line the server's end no longer takes. Through
tools/aw-mcp over stdio, test_aw_mcp_jobs.py's stand-in aw with login the program's own, on F30's stand-in machines
against the fake Proxmox and the fake gh: the code and the page in the result, the pool the run's own host counts in
it, and the code's bytes in no file of the test's, the job's record, events and text log among them.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import test_aw_login
from aw_machine import SSH_FOLDER
from aw_signins import DEVICE_CODE
from harness import REPO
from test_aw_configure import _provisioned
from test_aw_mcp_jobs import CANCEL_WITHIN, STANDIN, _call, _ended, _next, _serve, _text, made_world

from claude_vm.cli import mcp_runs
from claude_vm.engine import login, signin_github
from claude_vm.fleet import overrides, paths
from claude_vm.guest.signin import github as device
from claude_vm.runs import detached
from claude_vm.runs import job as jobs

made = test_aw_login.made
SERVER = "0123456789abcdef"
LOGIN = 'if words.VERBS[each].changes and each != "login":'
REAL_LOGIN = STANDIN.replace("if words.VERBS[each].changes:", LOGIN)
STARTED_WITHIN = 120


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
            assert detached.handed() is None and detached.handing({detached.CODE: code}) is None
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
