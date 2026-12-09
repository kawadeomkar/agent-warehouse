"""A run's line on a machine, its record's job: lib/claude_vm/engine/claims.py, the line's form in
lib/claude_vm/pve/record.py, this computer's own ID in lib/claude_vm/runs/computer.py, and status's line of another
computer's run in lib/claude_vm/cli/status_pool.py (card G22; docs/architecture/engine/4-engine.md §16.4).

Two state folders stand in for two computers against one fake (tests/molecule/fake_pve_api.py): the made fleet's own,
whose runs are aw's as a person runs it, and a second, whose job's line is written on the VM as that computer's run
writes it. The line read back as it was written, and refused where it is not of its form; one ID a state folder, kept; a
provision that starts a stopped VM writing its line and clearing it, the default going on beside another computer's line
and leaving it in place, machine_claims: refuse standing back with nothing sent, the line the refusal prints run as
printed taking it over, each --set it leaves out named, and --take-over putting this run's line in its place and
clearing it; a run's end leaving a line another computer took over; two computers beginning at once, under either rule;
destroy, code and login standing back under refuse, with --host too, and going on past it with --take-over, and
destroy meeting a line put while its question waited or while it stopped the VM, that VM's line naming it alone, which
runs as printed once a sibling is deleted, and saying a line it met twice once; status saying another computer's run,
and none of this computer's own."""

from __future__ import annotations

import dataclasses
import os
import re
import shlex
import subprocess
import threading
from pathlib import Path

import pytest
from aw_kit import aw_at_a_terminal, run_aw
from aw_machine import SSH_FOLDER
from fleet_fixture import Template
from harness import REPO, _pve
from pki import proxmox_pki
from test_aw_create import FIRST, SECOND, Made, _making, _ok
from test_aw_destroy import CSI, WINDOW
from test_aw_status_pool import _given

from claude_vm.cli import status_pool
from claude_vm.engine import claims, fleet
from claude_vm.engine import record as records
from claude_vm.fleet import hosts, paths
from claude_vm.hosts.model import Request
from claude_vm.pve import record as block
from claude_vm.pve.client import Unsent
from claude_vm.runs import computer
from claude_vm.runs import job as jobs
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS

JOB, OTHER_JOB = "3f9a0c1e7b2d4a58", "0123456789abcdef"
LINE = f"{JOB} from laptop.local (computer 0a1b2c3d4e5f6071), pid 4242, since 2026-11-29T10:00:00Z"


# ---------------------------------------------------------------- the line's form ----


def test_a_job_line_is_read_back_as_it_was_written_and_a_job_alone_is_one(monkeypatch) -> None:
    held = block.claim(LINE)
    assert held == block.Claim(JOB, "laptop.local", "0a1b2c3d4e5f6071", 4242, "2026-11-29T10:00:00Z")
    assert held.line() == LINE and held.said() == "a run from laptop.local since 2026-11-29T10:00:00Z"
    assert block.claim(JOB) == block.Claim(JOB) and block.job_of(LINE) == block.job_of(JOB) == JOB
    assert block.claim("") is None and block.job_of(None) == ""
    fields = {"kind": "vm", "uuid": "5b0c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3", "stage": "finished", "job": LINE}
    rendered = block.render("mine", fields)
    assert block.parse(rendered)["job"] == LINE
    # Two computers of one name: "a run from laptop.local" would read as this one's (card G47).
    monkeypatch.setattr(block.socket, "gethostname", lambda: "laptop.local")
    assert held.said() == "a run from another computer named laptop.local since 2026-11-29T10:00:00Z"
    nameless = dataclasses.replace(held, computer=block.UNNAMED)
    assert nameless.said() == "a run from another computer since 2026-11-29T10:00:00Z"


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


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, pki, worker_fleet):
    yield from _making(home, tmp_path, pki, True, worker_fleet)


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


def _written(line: block.Claim, rule: str, take_over: bool = False) -> block.Claim | None:
    """line taken on delta as a run takes it, through the made fleet's folder, which both computers share."""
    return _on_delta(lambda client, owned: claims.take(client, owned, line, rule, take_over))


def _on_delta(work):
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        [target] = fleet.requested(host, ("delta",), change=True).targets
        return work(host.client, target.owned)


def _printed(said: str, verb: str) -> list[str]:
    """The take-over line a refusal printed, as words after aw."""
    [found] = re.findall(rf"left the line behind, (aw {verb} \S.*?) takes it over", said)
    assert "--take-over" in found, found
    return shlex.split(found)[1:]


def _named(said: str) -> list[str]:
    """The settings a refusal says to give again, by name."""
    [names] = re.findall(r"give it its --set values again: (\w+(?:, \w+)*)", said)
    return names.split(", ")


def _host() -> str:
    where = paths.home(REPO)
    return hosts.reach(hosts.Layout(where), Request()).host.name


def _run(made: Made, words: list[str]) -> subprocess.CompletedProcess[str]:
    return run_aw(*words, home=made.home, first_on_path=(made.root / SSH_FOLDER,), timeout=180)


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


def test_the_refusal_s_take_over_line_run_as_printed_takes_the_vm_over(made, tmp_path) -> None:
    """The line a refusal offers is the run's own, --start among its options, with --take-over: run as printed, it
    starts the stopped VM and takes the other computer's line away (review 138, finding 1)."""
    _stopped_vm(made)
    theirs = _theirs(made, tmp_path)
    ran = made.deploy("delta", "--start", "--set", "machine_claims=refuse")
    _ok(ran, 2)
    words = _printed(_said(ran), "deploy")
    assert words == ["deploy", "delta", "--only", "provision", "--start", "--take-over"], words
    ran = _run(made, words)
    _ok(ran)
    assert f"{theirs.said()} was recorded on it, and --take-over put this run's line in its place" in _said(ran)
    assert made.status(FIRST) == "running" and made.record(FIRST).job == ""


def test_a_refusal_names_each_set_its_take_over_line_leaves_out_and_never_its_value(made, tmp_path) -> None:
    """The printer never prints a --set value, so the line leaves --set out and the refusal names each setting to give
    again, by name alone: a repair given proxmox_vm_force_update for this one run (review 147, finding 1)."""
    _stopped_vm(made)
    theirs = _theirs(made, tmp_path)
    ran = made.deploy("delta", "--start", "--set", "proxmox_vm_force_update=true", "--set", "machine_claims=refuse")
    _ok(ran, 2)
    said = _said(ran)
    assert "takes it over; give it its --set values again: " in said and _named(said) == ["proxmox_vm_force_update"]
    assert "proxmox_vm_force_update=true" not in said and made.record(FIRST).job == theirs.line()
    assert _printed(said, "deploy") == ["deploy", "delta", "--only", "provision", "--start", "--take-over"]


def test_the_take_over_line_repeats_every_option_the_run_was_given() -> None:
    asked = {"names": ["delta", "echo"], "only": "configure", "tags": "common", "remove_key": "", "start": False}
    asked |= {"host": "lab", "take_over": False, "set": ["machine_claims=refuse"], "cores": None, "check": False}
    shown = claims.again("deploy", asked, "", names=["delta"])
    want = "aw deploy delta --only configure --tags common --take-over"
    assert printer.line(shown.verb, shown.values, refused=False, host_flag=shown.host_flag) == want
    given = {"only": "provision", "repos": "web", "memory": "4G", "start": True}
    sized = claims.again("deploy", given, "", names=["a"])
    printed = printer.line(sized.verb, sized.values, refused=False, host_flag=sized.host_flag)
    assert {"--repos", "web", "--memory", "4G", "--start", "--take-over"} <= set(printed.split()), printed


def test_a_run_s_end_leaves_a_line_another_computer_took_over(made, tmp_path) -> None:
    """give_back clears only a line that still names this run's job (review 138, finding 3)."""
    _stopped_vm(made)
    mine = claims.this(_job(_here()))
    assert _written(mine, claims.REFUSE) is None and made.record(FIRST).job == mine.line()
    theirs = claims.this(_job(tmp_path / "second" / "state"))
    assert _written(theirs, claims.REFUSE, take_over=True) == mine
    _on_delta(lambda client, owned: claims.give_back(client, owned, mine))
    assert made.record(FIRST).job == theirs.line()
    _on_delta(lambda client, owned: claims.give_back(client, owned, theirs))
    assert made.record(FIRST).job == ""
    # A stopped run's line is not written (review 298, finding 5).
    stop = threading.Event()
    stop.set()
    with pytest.raises(Unsent):
        _on_delta(lambda client, owned: claims.take(client, owned, mine, claims.INFORM, False, stop))
    assert made.record(FIRST).job == ""


@pytest.mark.parametrize("rule", [claims.REFUSE, claims.INFORM])
def test_of_two_computers_that_begin_at_once_the_first_s_line_stands(made, tmp_path, monkeypatch, rule) -> None:
    """The other computer's line lands between this run's read and its write: the write's digest is refused, the VM read
    again, and under refuse this run stands back, under inform it leaves that line in place (review 138, finding 3)."""
    _stopped_vm(made)
    theirs = claims.this(_job(tmp_path / "second" / "state"))
    mine = claims.this(_job(_here()))
    real, applied = records.write, []

    def raced(client, vm, change, stop=None):
        def first(now):
            if not applied:
                real(client, vm, lambda found: dataclasses.replace(found, job=theirs.line()))
            applied.append(now.job)
            return change(now)

        return real(client, vm, first, stop)

    monkeypatch.setattr(claims.record, "write", raced)
    if rule == claims.REFUSE:
        with pytest.raises(claims.Claimed) as claimed:
            _written(mine, rule)
        assert claimed.value.met == theirs
    else:
        assert _written(mine, rule) == theirs
    assert applied == ["", theirs.line()] and made.record(FIRST).job == theirs.line()


def test_destroy_stands_back_under_refuse_and_its_printed_line_goes_on_past(made, tmp_path) -> None:
    """destroy writes no line, but under refuse another computer's stops it before its question, with nothing deleted,
    and the line it prints, its own with --take-over, deletes the VM under refuse too (review 138, finding 4)."""
    _stopped_vm(made)
    theirs = _theirs(made, tmp_path)
    off = ["--set", "destroy_save_sessions=false", "--set", "destroy_release=false"]
    refuse = ["--set", "machine_claims=refuse"]
    ran = _run(made, ["destroy", "delta", "--confirm", "delta", "--host", _host(), *off, *refuse])
    _ok(ran, 1)
    said = _said(ran)
    assert f"delta: {theirs.said()} is recorded on it, and machine_claims is refuse, so this run stands back" in said
    assert _named(said) == ["destroy_save_sessions", "destroy_release"], said
    assert made.record(FIRST).job == theirs.line()
    words = _printed(said, "destroy")
    assert words == ["destroy", "delta", "--confirm", "delta", "--take-over"], words
    ran = _run(made, [*words, *off, "--set", "machine_claims=refuse"])
    _ok(ran)
    assert f"delta: {theirs.said()} is recorded on it, and --take-over goes on past it" in _said(ran)
    assert FIRST not in [vm["vmid"] for vm in _pve(made.base, "GET", "cluster/resources")["data"] if "vmid" in vm]


def test_destroy_meets_a_line_another_computer_put_while_its_question_waited(made, tmp_path) -> None:
    """destroy reads the records again once its question is answered: under refuse, a run another computer began while
    the question waited stands it back, nothing deleted (review 147, finding 4)."""
    _stopped_vm(made)
    put: dict[str, block.Claim] = {}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if not put and b"to continue:" in output:
            put["theirs"] = claims.this(_job(tmp_path / "second" / "state"))
            _written(put["theirs"], claims.INFORM)
            os.write(master, b"yes\n")

    off = ("--set", "destroy_save_sessions=false", "--set", "destroy_release=false", "--set", "machine_claims=refuse")
    rc, output = aw_at_a_terminal("destroy", "delta", *off, home=made.home, act=act, size=WINDOW, timeout=180)
    said = " ".join(CSI.sub("", output.decode(errors="replace")).split())
    assert rc == 1 and f"{put['theirs'].said()} is recorded on it, and machine_claims is refuse" in said, said
    assert made.record(FIRST).job == put["theirs"].line()


def test_destroy_deletes_nothing_under_a_line_put_while_it_stopped_the_vm(made, tmp_path) -> None:
    """destroy checks the records a third time at the read its deletion is held to, after the stop: under refuse, a
    run another computer began while it stopped the VM fails it, not deleted (review 154, finding 1)."""
    made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    _pve(made.base, "PUT", "fake/task-polls", polls=10**6)
    put: dict[str, block.Claim] = {}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if not put and [entry for entry in made.sent() if entry["path"].endswith(f"/qemu/{FIRST}/status/stop")]:
            put["theirs"] = claims.this(_job(tmp_path / "second" / "state"))
            _written(put["theirs"], claims.INFORM)
            _pve(made.base, "PUT", "fake/task-polls", polls=0)
            _pve(made.base, "PUT", "fake/task-end")

    off = ("--set", "destroy_save_sessions=false", "--set", "destroy_release=false", "--set", "machine_claims=refuse")
    rc, output = aw_at_a_terminal(
        "destroy", "delta", "--confirm", "delta", *off, home=made.home, act=act, size=WINDOW, timeout=180
    )
    said = " ".join(CSI.sub("", output.decode(errors="replace")).split())
    theirs = put["theirs"]
    assert rc == EXITS["failed"] and f"{theirs.said()} is recorded on it, and machine_claims is refuse" in said, said
    assert f"delta: not deleted - {theirs.said()}" in said and made.record(FIRST).job == theirs.line()
    assert "so it is still there" not in said, said
    assert not [entry for entry in made.sent() if entry["method"] == "DELETE"]


def test_destroy_s_third_check_offers_the_failed_vm_alone_whose_line_runs_once_its_sibling_is_deleted(
    made, tmp_path
) -> None:
    """Of two VMs, the one met by a line put while destroy stopped it fails alone and its sibling is deleted: its
    refusal's line names it alone, as the run was asked, so run as printed it is not refused for the sibling gone, and
    takes the VM over under refuse (review 157, finding 1)."""
    made.stand_in("one", FIRST)
    made.stand_in("two", SECOND)
    _ok(made.deploy("delta", "echo"))
    _pve(made.base, "PUT", "fake/task-polls", polls=10**6)
    put: dict[str, block.Claim] = {}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if not put and [entry for entry in made.sent() if entry["path"].endswith(f"/qemu/{FIRST}/status/stop")]:
            put["theirs"] = claims.this(_job(tmp_path / "second" / "state"))
            _written(put["theirs"], claims.INFORM)
            _pve(made.base, "PUT", "fake/task-polls", polls=0)
            _pve(made.base, "PUT", "fake/task-end")

    off = ("--set", "destroy_save_sessions=false", "--set", "destroy_release=false", "--set", "machine_claims=refuse")
    rc, output = aw_at_a_terminal(
        "destroy", "delta", "echo", "--confirm", "delta,echo", *off, home=made.home, act=act, size=WINDOW, timeout=180
    )
    said = " ".join(CSI.sub("", output.decode(errors="replace")).split())
    listed = [vm["vmid"] for vm in _pve(made.base, "GET", "cluster/resources")["data"] if "vmid" in vm]
    assert rc == EXITS["failed"] and FIRST in listed and SECOND not in listed, said
    assert f"delta: not deleted - {put['theirs'].said()}" in said, said
    printed = set(re.findall(r"left the line behind, (aw destroy \S.*?) takes it over", said))
    assert printed == {"aw destroy delta --confirm delta --take-over"}, said
    ran = _run(made, [*shlex.split(printed.pop())[1:], *off])
    _ok(ran)
    assert "is no VM of the pool" not in _said(ran)
    assert FIRST not in [vm["vmid"] for vm in _pve(made.base, "GET", "cluster/resources")["data"] if "vmid" in vm]


def test_destroy_goes_on_under_inform_and_says_the_other_run_once(made, tmp_path) -> None:
    """Under inform the same line is met before the deletion and again at the read after the stop: said once."""
    made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    theirs = _theirs(made, tmp_path)
    off = ["--set", "destroy_save_sessions=false", "--set", "destroy_release=false"]
    ran = _run(made, ["destroy", "delta", "--confirm", "delta", *off])
    _ok(ran)
    met = f"delta: {theirs.said()} is recorded on it, so two runs may be changing it: this one goes on"
    assert _said(ran).count(met) == 1, _said(ran)
    assert FIRST not in [vm["vmid"] for vm in _pve(made.base, "GET", "cluster/resources")["data"] if "vmid" in vm]


def test_code_stands_back_under_refuse_and_goes_on_past_with_take_over(made, tmp_path) -> None:
    """delta runs, its agent reporting no address, so a run that goes on past the line stops there: a stopped VM is said
    stopped before any line is read (review 251, finding 2; tests/unit/test_aw_deploy.py)."""
    made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    _pve(made.base, "PUT", "fake/agent-answer", vmid=FIRST, result="[]")
    theirs = _theirs(made, tmp_path)
    given = ["--set", "vm_default_name=delta", "--set", "machine_claims=refuse"]
    ran = _run(made, ["code", "delta", "--host", _host(), *given])
    _ok(ran, 1)
    said = _said(ran)
    assert "takes it over; give it its --set values again: vm_default_name" in said and "=delta" not in said
    assert f"delta: {theirs.said()} is recorded on it, and machine_claims is refuse, so this run stands back" in said
    words = _printed(said, "code")
    assert words == ["code", "delta", "--take-over"], words
    said = _said(_run(made, [*words, "--set", "machine_claims=refuse"]))
    assert f"{theirs.said()} is recorded on it, and --take-over goes on past it" in said
    assert "is running and reported no address" in said and made.record(FIRST).job == theirs.line()


def test_login_stands_back_under_refuse_and_goes_on_past_with_take_over(made, tmp_path) -> None:
    """login writes no line, but a named machine another computer's run is on stands it back under refuse, that
    machine failed, nothing reached; its printed line, with --take-over, goes on past it (card G12)."""
    _stopped_vm(made)
    theirs = _theirs(made, tmp_path)
    refuse = ["--set", "machine_claims=refuse"]
    ran = _run(made, ["login", "delta", "--only", "claude", *refuse])
    _ok(ran, 2)
    said = _said(ran)
    assert f"delta: {theirs.said()} is recorded on it, and machine_claims is refuse, so this run stands back" in said
    assert "delta is stopped" not in said, said
    [printed] = set(re.findall(r"left the line behind, (aw login \S.*?) takes it over", said))
    words = shlex.split(printed)[1:]
    assert words == ["login", "delta", "--only", "claude", "--take-over"], words
    ran = _run(made, [*words, *refuse])
    _ok(ran, 2)
    said = _said(ran)
    assert f"{theirs.said()} is recorded on it, and --take-over goes on past it" in said, said
    assert "is stopped, so it was not signed in" in said and made.record(FIRST).job == theirs.line(), said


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
