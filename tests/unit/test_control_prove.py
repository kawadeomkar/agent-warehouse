"""The controller's two acts on an adopted machine in its hand-over (card L20f; docs/architecture/engine/11-control.md
§16.11), in this process:

- The scan's work (job/prove.py's scan): ssh-keyscan of the address and port the controller's machines.yml gives, the
  keys said in one event; none answered refused, saying where.
- The proof's work (Prove): the host key this computer holds filed for the fleet key under the machine's identity,
  then a login as the account listed, J5's read of the marker and sudo -n true, nothing else; another key filed, a
  login refused and sudo refused each fail the job, saying why.
- The kinds' arguments, grants and locks: a listed machine's identity alone, a proof's host key; one exclusive lock.
- The service's place of a listed machine from the controller's own machines.yml (opened.Opened.listed).
- The computer's side (client/handing.py's Relayed): the scan's keys kept, and the proof of a key held that the scan
  showed; a job refused or none held is a proof that failed, with its why."""

from __future__ import annotations

import asyncio
import io
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from claude_vm.control import adopted, names
from claude_vm.control.client import handing, state
from claude_vm.control.job import main as job_main
from claude_vm.control.job import prove
from claude_vm.control.service import jobs, opened
from claude_vm.control.service.api import Refused as Answered
from claude_vm.fleet import paths
from claude_vm.guest import marker
from claude_vm.ssh import runner

PI = runner.listed_identity("pi")
VM = "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"
HOST = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDiN4f9MRQK2rmbAW1oyWLUf6tfX5oTqwuPykg0QlybF"
OTHER = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAbd2Y0g5vZGxm0EdR8n2T2p8mGb3iT2q0g2y3Rj8Xq1"
PLACE = {"name": "pi", "address": "192.0.2.30", "user": "dev", "port": 2222}


class _Process:
    def __init__(self, out: bytes, status: int = 0) -> None:
        self.out, self.returncode = out, status

    async def communicate(self, given: bytes) -> tuple[bytes, bytes]:
        return self.out, b""


class _Ctx:
    """A job's context of the test's own: its arguments, what it started, the keys it filed and its events."""

    def __init__(self, arguments: Mapping[str, object], out: bytes = b"", filed: str = "") -> None:
        self.arguments = dict(arguments)
        self.out, self.refused = out, filed
        self.started: list[list[str]] = []
        self.filed: list[tuple[str, str]] = []
        self.events: list[tuple[str, str | None, str, dict[str, object]]] = []

    async def start(self, argv: list[str], **_: object) -> _Process:
        self.started.append(list(argv))
        return _Process(self.out)

    async def file(self, host: str, key: str) -> bool:
        if self.refused:
            raise Answered(self.refused)
        self.filed.append((host, key))
        return True

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append((kind, machine, text, data))
        return len(self.events)


@pytest.mark.anyio
async def test_the_scan_says_the_keys_at_the_listed_address_and_port_and_none_answered_is_refused() -> None:
    out = f"# 192.0.2.30:2222 SSH-2.0-OpenSSH_9.6\n192.0.2.30 {HOST}\n[192.0.2.30]:2222 {HOST}\nbad line\n".encode()
    ctx = _Ctx({prove.MACHINE: PI, prove.PLACE: PLACE}, out)
    assert await prove.scan(ctx) == "succeeded"  # type: ignore[arg-type]
    assert ctx.started == [[prove.SSH_KEYSCAN, "-T", str(prove.SCAN_WAIT), "-p", "2222", "--", "192.0.2.30"]]
    said = prove.SCAN_SAID.format(name="pi", address="192.0.2.30", port=2222, count=1)
    assert ctx.events == [(prove.SCANNED, PI, said, {prove.KEYS: [HOST]})]
    with pytest.raises(job_main.Refused) as refused:
        await prove.scan(_Ctx({prove.MACHINE: PI, prove.PLACE: PLACE}, b"# nothing\n"))  # type: ignore[arg-type]
    assert str(refused.value) == prove.UNSCANNED.format(name="pi", address="192.0.2.30", port=2222)


@pytest.mark.anyio
async def test_the_proof_files_the_key_held_logs_in_reads_the_marker_and_runs_sudo_and_each_other_end_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads: list[object] = []
    sudo: list[object] = []
    ran: list[list[str]] = []

    async def read(job: object, target: object, **_: object) -> object:
        return reads.pop(0)

    async def run(job: object, target: object, words: list[str], *_: object) -> object:
        ran.append(list(words))
        return sudo.pop(0)

    reached: list[tuple[str, str, str]] = []

    async def reach(ctx: object, identity: str, place: prove.Listed, key: str) -> tuple[object, object, dict[str, str]]:
        reached.append((identity, place.user, key))
        return None, SimpleNamespace(identity=identity), {}  # type: ignore[return-value]

    monkeypatch.setattr(marker, "read", read)
    monkeypatch.setattr(runner, "run", run)
    work = prove.Prove(reach=reach)
    asked = {prove.MACHINE: PI, prove.KEY: f"{HOST} root@pi", prove.PLACE: PLACE}
    reads.extend([marker.Absent(), marker.NotReached("Permission denied (publickey)."), marker.Absent()])
    sudo.extend([runner.Done(0, (), ""), runner.Done(1, (), "sudo: a password is required")])
    ctx = _Ctx(asked)
    assert await work(ctx) == "succeeded"  # type: ignore[arg-type]
    assert ctx.filed == [(PI, HOST)] and reached == [(PI, "dev", HOST)] and ran[0][1:] == ["-n", "true"]
    assert ctx.events == [(prove.PROVED, PI, prove.SAID.format(name="pi", user="dev"), {})]
    ends = [
        prove.UNREACHED.format(name="pi", user="dev", why="Permission denied (publickey)."),
        prove.UNSUDO.format(name="pi", user="dev", why="sudo: a password is required"),
    ]
    for end in ends:
        with pytest.raises(job_main.Refused) as refused:
            await work(_Ctx(asked))  # type: ignore[arg-type]
        assert str(refused.value) == end
    with pytest.raises(job_main.Refused) as refused:
        await work(_Ctx(asked, filed="host.differs"))  # type: ignore[arg-type]
    assert str(refused.value) == prove.OTHER_FILED.format(name="pi", code="host.differs")
    assert len(reached) == 3


def test_a_scan_and_a_proof_name_a_listed_machine_alone_a_proof_its_host_key_and_each_locks_that_machine() -> None:
    assert prove.grant(names.SCAN_MACHINE, {prove.MACHINE: PI}) == (names.SCAN_MACHINE, PI)
    assert prove.grant(names.PROVE_MACHINE, {prove.MACHINE: PI, prove.KEY: HOST}) == (names.PROVE_MACHINE, PI)
    assert prove.grant(names.TAKE_MACHINE, {prove.MACHINE: PI}) is None
    refused = [
        (names.SCAN_MACHINE, {prove.MACHINE: VM}),
        (names.SCAN_MACHINE, {prove.MACHINE: PI, prove.KEY: HOST}),
        (names.PROVE_MACHINE, {prove.MACHINE: PI}),
        (names.PROVE_MACHINE, {prove.MACHINE: PI, prove.KEY: HOST, "other": 1}),
        (names.SCAN_MACHINE, {prove.MACHINE: "pi"}),
    ]
    for kind, arguments in refused:
        with pytest.raises(job_main.Refused):
            prove.grant(kind, arguments)
    for key in ("ssh-ed25519 AAAA", f"{PI} {HOST}", 7):
        with pytest.raises(job_main.Refused):
            prove.keyed({prove.KEY: key})
    for plan in (prove.SCAN_PLAN, prove.PROVE_PLAN):
        assert plan.locks({prove.MACHINE: PI}) == {jobs.machine(PI): jobs.Mode.EXCLUSIVE}
    for place in ({**PLACE, "port": "22"}, {**PLACE, "user": ""}, None):
        with pytest.raises(job_main.Refused):
            prove.placed(place)


def test_the_service_places_a_listed_machine_by_the_controller_s_own_machines_yml(tmp_path: Path) -> None:
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    folder = paths.fleet_dir(home)
    folder.mkdir(parents=True)
    (folder / "machines.yml").write_text(
        "pi:\n  address: 192.0.2.30\n  user: dev\n  port: 2222\nbox:\n  address: box.example\n  user: owner\n"
    )
    fleet = SimpleNamespace(home=home, held={})
    listed = opened.Opened.listed
    assert listed(fleet, PI) == PLACE  # type: ignore[arg-type]
    box = {"name": "box", "address": "box.example", "user": "owner", "port": 22}
    assert listed(fleet, runner.listed_identity("box")) == box  # type: ignore[arg-type]
    assert listed(fleet, runner.listed_identity("gone")) is None  # type: ignore[arg-type]
    (folder / "machines.yml").write_text("pi: [\n")
    assert listed(fleet, PI) is None  # type: ignore[arg-type]


def test_the_computer_proves_a_key_it_holds_that_the_scan_showed_and_a_refusal_is_a_failed_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers: list[object] = []
    asked: list[tuple[str, dict[str, object]]] = []

    def ran(kind: str, params: Mapping[str, object], *_: object) -> object:
        asked.append((kind, dict(params)))
        return answers.pop(0)

    monkeypatch.setattr(handing, "ran", ran)
    client = state.Controller("c", "aw-control", "computer1", Path("/nonexistent"))
    held = {"pi": (OTHER, HOST), "box": (OTHER,)}
    relayed = handing.Relayed("c", client, Path("/nonexistent"), held, err=io.StringIO())
    answers.extend([({"kind": prove.SCANNED, prove.KEYS: [HOST]},), (), "the controller refused machine.scan: no"])
    assert asyncio.run(relayed.scanned("pi")) == (HOST,)
    assert asyncio.run(relayed.proved("pi")) == adopted.Proof(True)
    assert asked[-1] == (names.PROVE_MACHINE, {prove.MACHINE: PI, prove.KEY: HOST})
    assert asyncio.run(relayed.scanned("box")) == adopted.Unseen("the controller refused machine.scan: no")
    relayed.seen["box"] = (HOST,)
    assert asyncio.run(relayed.proved("box")) == adopted.Proof(False, handing.UNHELD)
    answers.append("Permission denied (publickey).")
    assert asyncio.run(relayed.proved("pi")) == adopted.Proof(False, "Permission denied (publickey).")
    assert len(asked) == 4


def test_a_job_s_end_is_its_events_where_it_succeeded_and_else_its_own_last_word(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from claude_vm.control.client import follow, remote, transport

    class _Session:
        def close(self) -> None:
            pass

    starts: list[object] = [transport.Answered("job.refused", "refused", {}), ("j1", _Session(), None)]
    starts.append(("j2", _Session(), None))

    def start(*given: object) -> object:
        answer = starts.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def followed(job: str, draw: Any, *given: object, **named: object) -> object:
        draw({"kind": prove.SCANNED, "machine": PI})
        if job == "j2":
            draw({"kind": "end", "text": "Refused: no host key answered"})
            return SimpleNamespace(stopped=False, state="failed", skewed="", lost="")
        return SimpleNamespace(stopped=False, state="succeeded", skewed="", lost="")

    monkeypatch.setattr(remote, "_start", start)
    monkeypatch.setattr(follow, "follow", followed)
    client = state.Controller("c", "aw-control", "computer1", Path("/nonexistent"))
    err = io.StringIO()
    ends = [handing.ran(names.SCAN_MACHINE, {}, client, Path("/n"), lambda *_: _Session(), err) for _ in "abc"]
    assert ends == [
        handing.REFUSED.format(kind=names.SCAN_MACHINE, why="refused"),
        ({"kind": prove.SCANNED, "machine": PI},),
        "no host key answered",
    ]
