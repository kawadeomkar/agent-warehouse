"""A run's line on a machine, its record's job: lib/claude_vm/engine/claims.py, the line's form in
lib/claude_vm/pve/record.py, this computer's own ID in lib/claude_vm/runs/computer.py, and status's line of another
computer's run in lib/claude_vm/cli/status_pool.py (card G22; docs/architecture/engine.md §16.4).

Two state folders stand in for two computers against one fake (tests/molecule/fake_pve_api.py): the made fleet's own,
whose runs are aw's as a person runs it, and a second, whose job's line is written on the VM as that computer's run
writes it. The line read back as it was written, and refused where it is not of its form; one ID a state folder, kept;
a provision that starts a stopped VM writing its line and clearing it, the default going on beside another computer's
line and leaving it in place, machine_claims: refuse standing back with nothing sent, and --take-over putting this
run's line in its place and clearing it; status saying another computer's run, and none of this computer's own."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from harness import REPO, _pve
from pki import proxmox_pki
from test_aw_create import FIRST, Made, _making, _ok
from test_aw_status_pool import _given

from claude_vm.cli import status_pool
from claude_vm.engine import claims, fleet
from claude_vm.fleet import hosts, paths
from claude_vm.hosts.model import Request
from claude_vm.pve import record as block
from claude_vm.runs import computer
from claude_vm.runs import job as jobs

JOB, OTHER_JOB = "3f9a0c1e7b2d4a58", "0123456789abcdef"
LINE = f"{JOB} from laptop.local (computer 0a1b2c3d4e5f6071), pid 4242, since 2026-11-29T10:00:00Z"


# ---------------------------------------------------------------- the line's form ----


def test_a_job_line_is_read_back_as_it_was_written_and_a_job_alone_is_one() -> None:
    held = block.claim(LINE)
    assert held == block.Claim(JOB, "laptop.local", "0a1b2c3d4e5f6071", 4242, "2026-11-29T10:00:00Z")
    assert held.line() == LINE and held.said() == "a run from laptop.local since 2026-11-29T10:00:00Z"
    assert block.claim(JOB) == block.Claim(JOB) and block.job_of(LINE) == block.job_of(JOB) == JOB
    assert block.claim("") is None and block.job_of(None) == ""
    fields = {"kind": "vm", "uuid": "5b0c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3", "stage": "finished", "job": LINE}
    rendered = block.render("mine", fields)
    assert block.parse(rendered)["job"] == LINE


@pytest.mark.parametrize(
    "value",
    [
        "not-a-job",
        f"{LINE}\n",
        f"{JOB}\n",
        LINE.replace("pid 4242", "pid 0"),
        LINE.replace("(computer 0a1b2c3d4e5f6071)", "(computer 0A1B2C3D4E5F6071)"),
        LINE.replace("laptop.local", "a laptop"),
        LINE.replace("2026-11-29T10:00:00Z", "yesterday"),
        f"{JOB} from laptop.local",
    ],
)
def test_a_job_line_not_of_its_form_is_refused_by_both_readers(value) -> None:
    with pytest.raises(ValueError):
        block.claim(value)
    notes = "\n".join(
        [block.BEGIN.format(format=block.FORMAT), "kind: vm", "stage: cloning", f"job: {value}", block.END]
    )
    if "\n" not in value:
        with pytest.raises(block.Unreadable):
            block.parse(notes)


# ---------------------------------------------------------------- this computer's own ID ----


def test_a_state_folder_keeps_one_id_made_at_its_first_use(tmp_path) -> None:
    one, two = tmp_path / "one" / "state", tmp_path / "two" / "state"
    assert computer.read(one) == ""
    made = computer.own(one)
    assert computer.ID.fullmatch(made) and computer.own(one) == made == computer.read(one)
    assert f"(?P<id>{computer.ID.pattern})" in block.JOB.pattern
    assert computer.own(two) != made
    (two / paths.COMPUTER).write_text("not an ID\n")
    assert computer.read(two) == ""
    with pytest.raises(ValueError):
        computer.own(two)


def _job(state: Path) -> jobs.Job:
    return jobs.create(state / paths.JOBS, "deploy", "aw deploy delta", "lab", [], {"kind": "terminal"}, True)


def test_a_run_s_line_names_its_job_its_computer_s_id_its_pid_and_its_start(tmp_path) -> None:
    state = tmp_path / "state"
    job = _job(state)
    mine = claims.this(job)
    record = job.read()
    assert (mine.job, mine.computer_id, mine.pid) == (job.id, computer.read(state), record["pid"])
    assert block.claim(mine.line()) == mine and block.STAMP.fullmatch(mine.since)


# ---------------------------------------------------------------- two computers, one fake ----


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@pytest.fixture
def made(home, tmp_path, pki):
    yield from _making(home, tmp_path, pki, True)


def _here() -> Path:
    """The made fleet's own state folder: the first computer's."""
    return paths.state(paths.home(REPO))


def _stopped_vm(made: Made) -> None:
    made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    _pve(made.base, "POST", f"nodes/pve/qemu/{FIRST}/status/stop")
    assert made.status(FIRST) == "stopped" and made.record(FIRST).job == ""


def _theirs(made: Made, tmp_path: Path) -> block.Claim:
    """The line a run of the second computer writes on delta: its own job, in its own state folder."""
    theirs = claims.this(_job(tmp_path / "second" / "state"))
    _written(theirs, claims.INFORM)
    assert made.record(FIRST).job == theirs.line()
    return theirs


def _written(line: block.Claim, rule: str) -> block.Claim | None:
    """line taken on delta as a run takes it, through the made fleet's folder, which both computers share."""
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        [target] = fleet.requested(host, ("delta",), change=True).targets
        return claims.take(host.client, target.owned, line, rule, False)


def _said(ran: subprocess.CompletedProcess[str]) -> str:
    return " ".join((ran.stdout + ran.stderr).split())


def test_a_run_writes_its_line_and_clears_it_at_its_end(made) -> None:
    _stopped_vm(made)
    lines: list[str] = []
    sent = len(made.sent())
    _ok(made.deploy("delta", "--start"))
    for entry in made.writes(sent):
        if "description" in entry["params"]:
            lines.append(str((block.parse(entry["params"]["description"]) or {}).get("job", "")))
    [written, cleared] = lines
    assert block.claim(written).computer_id == computer.read(_here())
    assert cleared == "" and made.record(FIRST).job == "" and made.status(FIRST) == "running"


def test_the_default_goes_on_beside_another_computer_s_line_and_leaves_it(made, tmp_path) -> None:
    _stopped_vm(made)
    theirs = _theirs(made, tmp_path)
    ran = made.deploy("delta", "--start")
    _ok(ran)
    assert made.status(FIRST) == "running" and made.record(FIRST).job == theirs.line()
    assert f"{theirs.said()} is recorded on it, so two runs may be changing it" in _said(ran)


def test_under_refuse_a_run_stands_back_from_another_computer_s_line_and_take_over_clears_it(made, tmp_path) -> None:
    _stopped_vm(made)
    theirs = _theirs(made, tmp_path)
    sent = len(made.sent())
    ran = made.deploy("delta", "--start", "--set", "machine_claims=refuse")
    _ok(ran, 2)
    said = _said(ran)
    assert f"delta: {theirs.said()} is recorded on it, and machine_claims is refuse, so this run stands back" in said
    assert "takes it over" in said and "--take-over" in said and "aw deploy delta" in said
    assert made.writes(sent) == [] and made.status(FIRST) == "stopped" and made.record(FIRST).job == theirs.line()
    ran = made.deploy("delta", "--start", "--take-over", "--set", "machine_claims=refuse")
    _ok(ran)
    assert "--take-over put this run's line in its place" in _said(ran)
    assert made.status(FIRST) == "running" and made.record(FIRST).job == ""


def test_a_line_of_this_computer_s_own_is_replaced_and_never_stood_back_from(made, tmp_path) -> None:
    # A run of this computer's that ended before it took its line away: the kernel's locks keep this computer's runs
    # apart, so under refuse too its line is this run's to replace.
    _stopped_vm(made)
    _written(claims.this(_job(_here())), claims.REFUSE)
    ran = made.deploy("delta", "--start", "--set", "machine_claims=refuse")
    _ok(ran)
    assert made.status(FIRST) == "running" and made.record(FIRST).job == ""


# ---------------------------------------------------------------- status ----


def test_status_says_another_computer_s_run_and_none_of_this_computer_s_own(monkeypatch, tmp_path) -> None:
    given = _given(tmp_path)
    reader = status_pool.Pool(given)
    reader.read[9010] = status_pool._Read({"vmid": 9010, "name": "alpha"}, {"job": LINE})
    monkeypatch.setattr(status_pool.jobs, "find", lambda folder, job: None)
    [item] = reader._jobs([{"vmid": 9010, "name": "alpha"}])
    assert item["level"] == "todo" and item["text"].startswith("a run from laptop.local since 2026-11-29T10:00:00Z")
    assert item["command"].startswith(f"aw logs {JOB}") and "on that computer" in item["command"]
    # The same line, its computer's ID this state folder's: this computer's own run, said only where it was lost.
    state = Path(given["jobs"]).parent
    state.mkdir(parents=True, exist_ok=True)
    (state / paths.COMPUTER).write_text("0a1b2c3d4e5f6071\n")
    assert reader._jobs([{"vmid": 9010, "name": "alpha"}]) == []
    monkeypatch.setattr(status_pool.jobs, "find", lambda folder, job: object())
    monkeypatch.setattr(status_pool.jobs, "state", lambda found: "lost")
    [item] = reader._jobs([{"vmid": 9010, "name": "alpha"}])
    assert item["level"] == "problem" and "(lost)" in item["text"]
