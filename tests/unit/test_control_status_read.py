"""The status read job, lib/claude_vm/control/job/status_read.py, and its child, lib/claude_vm/cli/status_given.py
(card L14; docs/architecture/engine/11-control.md §16.11).

The job asks the key holder for the probe key and each host's audit token alone, puts the key in an ssh-agent that is
its own child and gone with its socket once the job ends, and reads each host through a child whose standard input
carries the host's settings and token: the child's document is status --json's report, read from the fake through GET
alone, each VM's unapplied change and the attention list's todos as status --json says them, since each VM of the pool
is given its desired digest and one given none is not known; a host whose VMs are reached through it is refused in a
line of its own, the read job taking no hop; a read past its deadline is killed with its whole session and one that
ends with no report lands nothing, each said by an event. Its work writes no file of the job's own. The service's
side: the row put only where it is missing or changed, a second read job refused by its lock while one runs, its grant
the read's kind whatever its arguments, and the documents read from the job's folder as regular files whose host is
their name's.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import test_control_schedule as scheduled
from fleet_fixture import Template, recorded
from harness import REPO
from pki import proxmox_pki
from test_aw_status_pool import API_ONLY, FLEET_VMS, _aw, _made, _report

from claude_vm.cli import status_given, status_inputs, status_pool
from claude_vm.control import names
from claude_vm.control.job import main, status_read
from claude_vm.control.keys import service as keys_service
from claude_vm.control.keys import store
from claude_vm.control.names import Role
from claude_vm.control.service import api, starter
from claude_vm.fleet import paths, vaultkey
from claude_vm.runs import job as runs
from claude_vm.schema import patterns
from claude_vm.secret import Secret

JOB = "0123456789abcdef"
LIB = str(REPO / "lib")
STAND_IN = "stand_in"
READER = api.Caller(frozenset({names.READ_STATUS}), role=Role.ROOT)


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def held(home, tmp_path, pki, engine_guard, worker_fleet):
    """E4's whole fleet against the fake, the fake holding the token to the table of privileges (its decided.log)."""
    yield from _made(home, tmp_path, pki, engine_guard, worker_fleet, enforce=True)


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for the agent's socket on macOS, with the probe key's pair made in it."""
    with tempfile.TemporaryDirectory(prefix="l14-", dir="/tmp") as folder:
        made = subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "reader", "-f", f"{folder}/probe"],
            capture_output=True, timeout=30,
        )  # fmt: skip
        assert made.returncode == 0, made.stderr
        yield Path(folder)


class Holder:
    """The key holder as the job's grant reaches it: each name asked kept, answered from values or a token."""

    def __init__(self, values: Mapping[str, str]) -> None:
        self.values = values
        self.asked: list[str] = []

    async def ask(self, method: str, params: Mapping[str, object]) -> dict[str, object]:
        assert method == "secret.get"
        self.asked.append(str(params["name"]))
        return {"value": self.values.get(str(params["name"]), "a-token-of-the-test")}


def _context(jobs_folder: Path, home: Path, arguments: Mapping[str, object], holder: Holder) -> tuple[Any, Any]:
    """main.Context over a stand-in of what it reads of its main.Job: the job's folder open, its events kept."""
    (jobs_folder / JOB).mkdir(parents=True)
    said: list[tuple[str, str, dict[str, object]]] = []

    def add(kind: str, machine: str | None, text: str, **data: object) -> int:
        said.append((kind, text, data))
        return len(said)

    job = SimpleNamespace(
        id=JOB, method=names.READ_STATUS, arguments=arguments, home=str(home), stopping=asyncio.Event(), children=[],
        runs=[], folder=os.open(jobs_folder / JOB, os.O_RDONLY | os.O_DIRECTORY), events=SimpleNamespace(add=add),
        said=said, granted=lambda: holder, held=Secret,
    )  # fmt: skip
    return job, main.Context(cast("main.Job", job))


def _child(short: Path) -> list[str]:
    """The child as the job starts it, lib/ put on its path first, as no test installs the package; with stand_in in
    its settings it hangs, a sleeper in its session, or ends with no report; else it notes the agent's keys first."""
    code = (
        "import io, json, subprocess, sys, time\n"
        f"sys.path.insert(0, {LIB!r})\n"
        "given = json.loads(sys.stdin.buffer.read())\n"
        f"said = given.pop({STAND_IN!r}, None)\n"
        "if said == 'hang':\n"
        "    sleeper = subprocess.Popen(['sleep', '60'])\n"
        "    open(sys.argv[1] + '.sleeper', 'w').write(str(sleeper.pid))\n"
        "    time.sleep(60)\n"
        "if said == 'mute':\n"
        "    sys.exit(4)\n"
        "open(sys.argv[1], 'wb').write(subprocess.run(['ssh-add', '-L'], capture_output=True).stdout)\n"
        "from claude_vm.cli import status_given\n"
        "sys.exit(status_given.main(stdin=io.BytesIO(json.dumps(given).encode())))\n"
    )
    return [sys.executable, "-c", code, str(short / "seen")]


def _code(reply: Mapping[str, object], key: str = "code") -> object:
    error = reply.get("error")
    return error["data"].get(key) if isinstance(error, dict) else None


def _ended(job: Any, short: Path) -> None:
    assert not os.path.lexists(short / status_read.AGENT)
    assert job.children and all(child.process.returncode is not None for child in job.children)
    os.close(job.folder)


def _todos(report: Mapping[str, Any]) -> list[tuple[str, str, list[str]]]:
    return [(item["vm"], item["text"], item["command"].split()[1:]) for item in report["attention"]
            if item["level"] == "todo"]  # fmt: skip


@pytest.mark.anyio
async def test_a_host_s_read_lands_status_json_s_report_through_get_alone_and_leaves_no_agent(
    held, home, tmp_path, short
) -> None:
    where = paths.home(REPO)
    key = vaultkey.open(where, key_file="", key_command=())
    # alpha converged to what its settings make now, beta to another digest, gamma to none: no, yes and not known.
    opts = status_inputs.Opts(emit=True, json=True)
    converged = status_inputs.load(where, held.host, opts, environ=os.environ, key=key)["pool"]["desired"]("alpha")
    alpha, beta, _ = FLEET_VMS
    recorded(held.base, [alpha], converged=converged)
    recorded(held.base, [beta], converged="b" * 64)
    settings = status_given.settings(where, held.host, environ=os.environ, key=key)
    json.dumps(settings)
    settings["opts"] = status_given.opts(str(tmp_path / "cache"), only=API_ONLY)
    # The same host routed through its Proxmox host, its VMs read: refused in its own line, nothing dialled.
    routed = json.loads(json.dumps(settings))
    routed["fleet"]["route"], routed["opts"] = "host", status_given.opts(str(tmp_path / "cache"))
    token = status_given.token(where, held.host, key)
    holder = Holder({store.PROBE_KEY: (short / "probe").read_text(), f"audit_token@{held.host}": token.reveal()})
    given = status_read.arguments({held.host: settings, "routed": routed})
    job, ctx = _context(tmp_path / "jobs", short, given, holder)
    assert await status_read.work(_child(short))(ctx) == "failed"
    _ended(job, short)
    assert sorted(holder.asked) == sorted([store.PROBE_KEY, f"audit_token@{held.host}", "audit_token@routed"])
    assert sorted((kind, text, data["host"]) for kind, text, data in job.said) == [
        (status_read.LANDED, "", held.host),
        (status_read.NOT_LANDED, status_given.hopped(held.host), "routed"),
    ]
    assert (short / "seen").read_text().split()[:2] == (short / "probe.pub").read_text().split()[:2]
    decided = [json.loads(line) for line in (tmp_path / "fake" / "pve" / "decided.log").read_text().splitlines()]
    assert decided and {entry["method"] for entry in decided} == {"GET"}
    document = (await status_read.Documents(tmp_path / "jobs").read(JOB))[held.host]
    assert isinstance(document, dict)
    report = _report(_aw(held, home, tmp_path, "--json", "--only", API_ONLY))
    assert set(document) == set(report)
    assert [vm["unapplied"] for vm in report["vms"]] == ["no", "yes", status_pool.NOT_KNOWN]
    assert document["vms"] == report["vms"]
    assert _todos(document) == _todos(report)
    changed = [vm for vm, text, _ in _todos(report) if text == status_pool.CHANGED_SINCE.format(name=vm)]
    assert changed == ["beta"]


def test_the_child_takes_no_hop_and_says_a_vm_given_no_digest_is_not_known(monkeypatch) -> None:
    monkeypatch.setattr(status_given, "_addresses", lambda name: [str(name)])
    every = status_inputs.Opts(emit=True, json=True)
    api_only = status_inputs.Opts(only=API_ONLY, emit=True, json=True)
    for setting, address, opts in [("host", "192.0.2.10", every), ("auto", "100.100.1.1", every)]:
        config = {"fleet": {"route": setting}, "hop": {"name": "lab", "host": address}}
        with pytest.raises(status_given.Refused) as refused:
            status_given.hopless(config, opts)
        assert str(refused.value) == status_given.hopped("lab")
    for setting, address, opts in [("auto", "192.0.2.10", every), ("direct", "100.100.1.1", every),
                                 ("host", "100.100.1.1", api_only)]:  # fmt: skip
        config = {"fleet": {"route": setting}, "hop": {"name": "lab", "host": address}}
        status_given.hopless(config, opts)
        assert config == {"fleet": {"route": setting}}
    pool = status_pool.Pool.__new__(status_pool.Pool)
    pool.said, pool.host_flag, pool.desired = [], "", status_given.known({"alpha": "a" * 64})
    assert pool._unapplied("alpha", "a" * 64) == "no"
    assert pool._unapplied("delta", "b" * 64) == status_pool.NOT_KNOWN and pool.said == []
    assert status_read.REFUSED == status_given.SAID


@pytest.mark.anyio
async def test_a_read_past_its_deadline_is_killed_with_its_session_and_the_work_writes_no_file_of_the_job_s(
    tmp_path, short
) -> None:
    hosts = {"hung": {"opts": {}, STAND_IN: "hang"}, "mute": {"opts": {}, STAND_IN: "mute"}}
    holder = Holder({store.PROBE_KEY: (short / "probe").read_text()})
    job, ctx = _context(tmp_path / "jobs", short, status_read.arguments(hosts, deadline=1), holder)
    started = time.monotonic()
    assert await status_read.work(_child(short))(ctx) == "failed"
    assert time.monotonic() - started < 10
    _ended(job, short)
    assert holder.asked == [store.PROBE_KEY, "audit_token@hung", "audit_token@mute"]
    assert sorted((kind, data["host"], text) for kind, text, data in job.said) == [
        (status_read.NOT_LANDED, "hung", "it took longer than 1 s"),
        (status_read.NOT_LANDED, "mute", "its read ended with exit 4 and no report"),
    ]
    assert sorted(child.process.returncode for child in job.children)[0] == -signal.SIGKILL
    sleeper = int((short / "seen.sleeper").read_text())
    for _ in range(200):
        try:
            os.kill(sleeper, 0)
        except ProcessLookupError:
            break
        time.sleep(0.01)
    else:
        pytest.fail("the hung read's sleeper outlived its session's kill")
    assert os.listdir(tmp_path / "jobs" / JOB) == []
    assert main.NOT_WRITTEN == starter.UNIT
    job.folder = os.open(tmp_path / "jobs" / JOB, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in (runs.RECORD, main.EVENTS, main.INPUTS, main.NOT_WRITTEN, "../status-a.json", "status-a.txt"):
            with pytest.raises(main.Refused):
                ctx.write(name, "{}")
        ctx.write("status-a.json", "{}")
    finally:
        os.close(job.folder)
    assert os.listdir(tmp_path / "jobs" / JOB) == ["status-a.json"]


@pytest.mark.anyio
async def test_the_row_is_put_where_changed_a_second_read_is_refused_by_the_lock_and_only_whole_documents_are_read(
    tmp_path,
) -> None:
    given = status_read.arguments({"lab": {"opts": {}}})
    async with scheduled._service(tmp_path) as service:
        service.api = api.Api("3.1.0", (status_read.operation(service.jobs), service.scheduler.operation()))
        refused = [
            await service.api.dispatch(api.Request(names.READ_STATUS, {**said, "request_id": "r0"}), READER)
            for said in ({}, {status_read.SETTINGS: "[]"}, status_read.arguments({"../x": {}}))
        ]
        put = [
            await status_read.put(service.scheduler, given, now=1000),
            await status_read.put(service.scheduler, given, now=1000),
            await status_read.put(service.scheduler, given, now=1000, period=status_read.WATCHED),
        ]
        assert await service.scheduler.tick(service.api) == [status_read.ROW]
        (first,) = [str(row[0]) for row in await service.rows("SELECT id FROM jobs")]
        second = await service.api.dispatch(api.Request(names.READ_STATUS, {**given, "request_id": "r2"}), READER)
        folder = service.units.folders[first]
    assert put == [True, False, True]
    assert [_code(reply) for reply in refused] == [
        f"{names.READ_STATUS}.{status_read.SETTINGS}:type",
        *[f"{names.READ_STATUS}.{status_read.SETTINGS}:value"] * 2,
    ]
    assert (_code(second), _code(second, "holder")) == ("lock.held", first)
    assert status_read.grant(names.READ_STATUS, {"anything": 1}) == (names.READ_STATUS, status_read.TARGET)
    assert status_read.grant("deploy", {}) is None and patterns.full("vm_name", status_read.TARGET)
    assert keys_service.GRANTS[names.READ_STATUS].get == {store.AUDIT_TOKEN, store.PROBE_KEY}
    report = {"vms": [], "exit": 0}
    body = {"format": status_read.FORMAT, "host": "lab", "report": report}
    (folder / status_read.document("lab")).write_text(json.dumps(body))
    (folder / status_read.document("other")).write_text(json.dumps(body))
    (folder / "elsewhere.json").write_text(json.dumps({**body, "host": "linked"}))
    (folder / status_read.document("linked")).symlink_to(folder / "elsewhere.json")
    os.mkfifo(folder / status_read.document("fifo"))
    fifo = os.open(folder / status_read.document("fifo"), os.O_RDWR | os.O_NONBLOCK)
    os.write(fifo, json.dumps({**body, "host": "fifo"}).encode())
    (folder / status_read.document("torn")).write_text(json.dumps({**body, "host": "torn"})[:-3])
    try:
        found = await status_read.Documents(folder.parent).read(first)
    finally:
        os.close(fifo)
    assert found == {"lab": report}
    assert await status_read.Documents(folder.parent).read("../" + first) == {}
