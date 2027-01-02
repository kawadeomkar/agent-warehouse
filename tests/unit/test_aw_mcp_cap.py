"""The cap on the VMs agents' runs may create on a host (lib/claude_vm/cli/mcp_runs.py's cap_refusal;
docs/architecture/engine/3-cli.md, "The cap on what agents create").

Before the agents' server starts a deploy that may create a VM, it reads agents_vm_cap (aw settings) and the named
host's VMs (aw status --json --only vms), each a child, and counts the rows whose record says an agent's run made them:
past the cap it refuses, naming the setting, the count and the cap, before any job is made. Held here through
tools/mcp, with test_aw_mcp_jobs.py's stand-in aw, whose status and settings are the program's own, against the
fake Proxmox of E4's whole fleet; and cap_refusal alone for what the fake cannot easily say (a host not read).
"""

from __future__ import annotations

import json
import os
import select
import shutil
import threading
import time
import urllib.parse

import pytest
from aw_kit import run_aw
from fleet_fixture import HOST, NODE, Template, recorded, refusing_ssh, whole_fleet
from harness import _pve, _pve_vm, fake_fleet
from pki import proxmox_pki
from test_aw_mcp_jobs import Raw, _calls, _said, _text, made_world
from test_aw_status_pool import _agent_reads_decided

from claude_vm.cli import mcp_runs
from claude_vm.engine import deploy
from claude_vm.fleet import registry
from claude_vm.runs import job as jobs
from claude_vm.runs.locks import MACHINE
from claude_vm.schema.words import PLACEHOLDER, Line

# The fake's alpha, beta and gamma, and three more: five made by agents' runs, and zeta a person's.
MORE = ((9013, "delta"), (9014, "epsilon"), (9015, "zeta"))
AGENTS = (9010, 9011, 9012, 9013, 9014)
PERSON = 9015
DEFAULT = 5
# aw host --json's list, as the stand-in says it: the fleet's one host, the current one, as the stand-in's runs record.
PVE = {"hosts": [{"name": HOST, "current": True}], "where": {"unplaced": []}}
TWO = {
    "hosts": [{"name": HOST, "current": True}, {"name": "attic"}],
    "where": {"unplaced": [], "host": "attic"},
}


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


def _capped(home, tmp_path, engine_guard, template, enforce=False):
    pki = proxmox_pki(tmp_path / "pki", key_usage=True)
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=enforce):
        whole_fleet(home, base, directory, pki, template=template)
        for vmid, name in MORE:
            _pve_vm(base, vmid, name)
        recorded(base, AGENTS, made_by_agent=True)
        recorded(base, (PERSON,))
        engine_guard.first_on_path(refusing_ssh(home))
        with made_world(tmp_path, home) as world:
            (world.control / "settings.json").unlink()
            (world.control / "host.json").write_text(json.dumps(PVE))
            yield world, base


@pytest.fixture
def capped(home, tmp_path, engine_guard, worker_fleet):
    """E4's whole fleet against the fake with five VMs an agent's run made and one a person's, and the agents' server's
    world over it: (world, the fake's address)."""
    yield from _capped(home, tmp_path, engine_guard, worker_fleet)


@pytest.fixture
def capped_held(home, tmp_path, engine_guard, worker_fleet):
    """capped, with the fake holding the engine's token to the table of privileges (harness.fake_fleet's enforce): the
    test fails at its end where a request of the token's was a call no row of the table names."""
    yield from _capped(home, tmp_path, engine_guard, worker_fleet, enforce=True)


def _destroyed(base: str, vmid: int) -> None:
    """vmid deleted in the fake, once its task has ended."""
    upid = _pve(base, "DELETE", f"nodes/{NODE}/qemu/{vmid}")["data"]
    path = f"nodes/{NODE}/tasks/{urllib.parse.quote(upid, safe='')}/status"
    end = time.monotonic() + 30
    while _pve(base, "GET", path)["data"].get("status") != "stopped":
        assert time.monotonic() < end, f"VM {vmid}'s deletion did not end"
        time.sleep(0.1)


def _until(done, what: str, within: float = 60) -> None:
    end = time.monotonic() + within
    while not done():
        assert time.monotonic() < end, f"{what} did not come within {within} s"
        time.sleep(0.05)


def _started(world) -> list[list[str]]:
    """The command line of each detached run the server started."""
    return [each["argv"] for each in world.notes("program") if "--detach" in each["argv"]]


def _status_hosts(world) -> list[str | None]:
    """The host each status read the server asked for itself names, None where it names none: each a VMs' JSON read."""
    found = []
    for each in world.notes("program"):
        argv = each["argv"]
        if argv[:1] == ["status"]:
            assert {"--json", "--only", "vms"} <= set(argv) and len(argv) in (4, 6), argv
            found.append(argv[argv.index("--host") + 1] if "--host" in argv else None)
    return found


def _refused(result, made: int, cap: int) -> str:
    text = _text(result)
    assert result.is_error, text
    assert f"agents' runs made {made} of the VMs there now or are making them, and agents_vm_cap is {cap}" in text, text
    assert _said(Line("settings", {"name": "agents_vm_cap", "value": PLACEHOLDER})) in text, text
    return text


def test_a_sixth_create_is_refused_before_any_job_and_neither_a_person_s_vm_nor_the_jobs_count(capped) -> None:
    """Five VMs an agent's run made and a person's: a sixth is refused before any job folder is made, with the count,
    the cap and the setting; a deploy of a VM that exists creates nothing and runs; the job folders pruned, the count is
    Proxmox's and the next create is refused still. The status read is the current host's, or the one named."""
    world, _ = capped
    before = len(jobs.listed(world.jobs_dir))
    (sixth,) = _calls(world, ("deploy", {"names": ["eta"]}))
    assert "eta" in _refused(sixth, DEFAULT, DEFAULT)
    assert len(jobs.listed(world.jobs_dir)) == before and _started(world) == []
    (existing,) = _calls(world, ("deploy", {"names": ["alpha"], "project": "demo"}))
    assert not existing.is_error, _text(existing)
    (started,) = _started(world)
    assert "alpha" in started and "eta" not in started, started
    # The folder the window opens reaches the run (mcp_runs.py's deploy).
    assert "--project=demo" in started or started[started.index("--project") + 1] == "demo", started
    assert [each["verb"] for each in world.notes("run")] == ["deploy"]
    assert _status_hosts(world) == [None, None]
    assert len(jobs.listed(world.jobs_dir)) == before + 1
    shutil.rmtree(world.jobs_dir)
    named, unknown = _calls(
        world, ("deploy", {"names": ["eta"], "host": HOST}), ("deploy", {"names": ["eta"], "host": "attic"})
    )
    _refused(named, DEFAULT, DEFAULT)
    assert _status_hosts(world)[2:] == [HOST, "attic"]
    assert unknown.is_error and "attic" in _text(unknown), _text(unknown)
    assert len(_started(world)) == 1 and not world.jobs_dir.exists()


def test_the_cap_s_read_of_the_host_s_vms_is_one_the_table_of_privileges_covers_whole(capped_held, tmp_path) -> None:
    """The cap's read, aw status --json --only vms, with alpha and beta running and their agents answering: it reads
    each running VM's system and file systems through its guest agent with the engine's token, each read decided by
    the fake by its row on the VM, which it does under enforcement alone (review 204's fault F1), and every request of
    the token's is one a row of the table names, which the fake checks at the fleet's end (experiment X63 found the
    read's get-osinfo and get-fsinfo outside the table; card B37); the count is what it is without the check."""
    world, base = capped_held
    _pve(base, "PUT", "fake/agent-ready-after", polls=0)
    (sixth,) = _calls(world, ("deploy", {"names": ["eta"]}))
    _refused(sixth, DEFAULT, DEFAULT)
    assert _status_hosts(world) == [None]
    assert _agent_reads_decided(tmp_path / "fake") == {
        (vmid, read) for vmid in (9010, 9011) for read in ("get-osinfo", "get-fsinfo")
    }


def test_a_vm_an_agent_made_destroyed_lets_the_next_create_run(capped) -> None:
    """One of the five destroyed in Proxmox: four of the VMs there now, and the next create runs; the person's VM is
    never one of them, or the cap would hold at five still."""
    world, base = capped
    _destroyed(base, AGENTS[-1])
    (made,) = _calls(world, ("deploy", {"names": ["eta"]}))
    assert not made.is_error, _text(made)
    (started,) = _started(world)
    assert "eta" in started, started
    (beyond,) = _calls(world, ("deploy", {"names": ["eta", "theta"]}))
    _refused(beyond, DEFAULT - 1, DEFAULT)


def test_a_cap_of_0_is_no_cap_and_reads_no_vms(capped, home) -> None:
    """agents_vm_cap at 0 is no cap (D4's reading, the report's "0 for none" as run_detached_limit's): the sixth create
    runs, and the server asks status nothing."""
    world, _ = capped
    ran = run_aw("settings", "agents_vm_cap", "--value", "0", home=home)
    assert ran.returncode == 0, ran
    (made,) = _calls(world, ("deploy", {"names": ["eta"]}))
    assert not made.is_error, _text(made)
    assert len(_started(world)) == 1
    assert _status_hosts(world) == []


def test_an_agent_may_not_change_the_cap(capped) -> None:
    """The cap's row is one no agent may change, and the agents' server, asked to set it, sets nothing: the cap reads
    five after."""
    world, _ = capped
    assert registry.row("agents_vm_cap").agent is False
    (asked,) = _calls(world, ("settings_set", {"name": "agents_vm_cap", "value": "50"}))
    assert asked.is_error, _text(asked)
    (sixth,) = _calls(world, ("deploy", {"names": ["eta"]}))
    _refused(sixth, DEFAULT, DEFAULT)


def _rows(marked: int, *others: str, made: tuple[str, ...] = ()) -> dict:
    """A report of host with marked VMs an agent's run made (m0, m1, ..., and made) and others a person's."""
    vms = [{"name": name, "made_by_agent": True} for name in (*(f"m{each}" for each in range(marked)), *made)]
    return {"proxmox": {"unread": ""}, "vms": vms + [{"name": name, "made_by_agent": False} for name in others]}


@pytest.mark.parametrize(
    ("report", "names", "cap", "going", "refused"),
    [
        (_rows(4), ["b"], 5, set(), False),
        (_rows(4), ["b", "c"], 5, set(), True),
        (_rows(0, "a", "b"), ["c"], 1, set(), False),
        (_rows(1), ["m0"], 1, set(), False),
        (_rows(4), ["b"], 5, {"x"}, True),
        (_rows(4), ["b"], 5, {"m0"}, False),
        (_rows(4), ["x"], 5, {"x"}, False),
        (_rows(3, made=("a", "A")), ["b"], 5, set(), True),
        (_rows(3, made=("eta", "Eta", "ETA")), ["x"], 5, set(), True),
        (_rows(4), ["M0"], 4, set(), True),
        (_rows(4), ["b"], 5, {"M0"}, True),
        (_rows(4), ["b"], 6, {"Eta", "eta"}, True),
        (_rows(4), ["Eta"], 5, {"eta"}, True),
        (_rows(4, "zeta"), ["b"], 5, {"Zeta"}, True),
        (_rows(4, "zeta"), ["b"], 5, {"zeta"}, False),
    ],
    ids=[
        "under",
        "two-past",
        "a-person-s",
        "an-existing-name",
        "one-under-way",
        "under-way-and-marked-once",
        "a-name-under-way-already",
        "two-names-differing-in-case-are-two-vms",
        "three-names-differing-in-case-are-three",
        "a-name-in-another-case-is-new",
        "a-name-made-in-another-case-than-a-row-s",
        "two-names-under-way-alike-in-lower-case-are-two",
        "a-name-under-way-in-another-case-is-new",
        "a-name-asked-beside-a-row-in-another-case-counts",
        "a-name-asked-a-row-has-is-no-more",
    ],
)
def test_the_count_and_each_name_a_deploy_would_create(report, names, cap, going, refused) -> None:
    assert bool(mcp_runs.cap_refusal(report, names, cap, "", going)) is refused


def test_the_names_are_taken_as_the_run_takes_them() -> None:
    """A word holding commas is several VMs, and the run makes one of each (cli/habits.py), _ read as -, each once."""
    assert mcp_runs.taken(["eta,theta", "a_b", "a-b", "eta"]) == ["eta", "theta", "a-b"]


def test_the_runs_under_way_are_an_agent_s_running_deploys_on_the_host() -> None:
    mcp = {"kind": "mcp", "server": "0123456789abcdef"}
    records = [
        {"verb": "deploy", "starter": mcp, "host": "pve", "making": {"k": "Eta"}, "locks": [f"{MACHINE}pve@iota:x"]},
        {"verb": "deploy", "starter": mcp, "host": "pve", "inputs": {"names": ["Nu", "nu"]}},
        {"verb": "deploy", "starter": mcp, "host": "attic", "making": {"k": "theta"}, "locks": []},
        {"verb": "deploy", "starter": {"kind": "terminal"}, "host": "pve", "making": {"k": "kappa"}},
        {"verb": "login", "starter": mcp, "host": "pve", "locks": [f"{MACHINE}pve@lambda:x", "fleet:shared"]},
        {
            "verb": "deploy",
            "starter": mcp,
            "host": "pve",
            "inputs": {"names": ["Zeta", "mu"]},
            "locks": [f"{MACHINE}pve@zeta:x", f"{MACHINE}pve@mu:x"],
        },
    ]
    # A deploy that may create keeps its names for the count; a dry run and a configure, which create nothing, none.
    for values in ({"check": True, "names": ["xi"]}, {"only": "configure", "names": ["xi"]}):
        records.append({"verb": "deploy", "starter": mcp, "host": "pve", "inputs": deploy.inputs(values, ["xi"])})
    assert deploy.inputs({"names": ["xi"]}, ["xi"]) == {"names": ["xi"]} == deploy.inputs({"only": "provision"}, ["xi"])
    assert mcp_runs.under_way(records, "pve") == {"Eta", "Nu", "nu", "Zeta", "mu"}
    assert mcp_runs.under_way(records, "") == {"Eta", "Nu", "nu", "theta", "Zeta", "mu"}


@pytest.mark.parametrize(
    "report",
    [{"proxmox": {"unread": "Proxmox did not answer: timed out"}, "vms": []}, {"proxmox": {}}, None],
    ids=["unread", "no-rows", "no-report"],
)
def test_a_host_not_read_refuses_a_create_there_and_says_it(report) -> None:
    said = mcp_runs.cap_refusal(report, ["eta"], DEFAULT, "attic")
    assert "on the host attic" in said and "agents_vm_cap" in said, said
    assert "Only a deploy that may create a VM on the host attic is refused" in said, said
    if report and report["proxmox"]:
        assert "timed out" in said, said


def test_a_status_row_says_whether_an_agent_s_run_made_it(capped, home) -> None:
    """aw status --json's VM rows carry the record's mark: true for the five, false for the person's. The stopped ones
    of the five are one thing to do, its command the line that deletes them, as the person starts aw; the person's,
    stopped too, is not."""
    typed = {"AGENT_WAREHOUSE_STARTED_AS": "./aw"}
    ran = run_aw("status", "--json", "--only", "vms", home=home, env=typed, first_on_path=(refusing_ssh(home),))
    assert ran.returncode in (0, 1, 2), ran
    report = json.loads(ran.stdout)
    rows = {row["name"]: row.get("made_by_agent") for row in report["vms"]}
    assert rows == {"alpha": True, "beta": True, "gamma": True, "delta": True, "epsilon": True, "zeta": False}, rows
    assert [row["state"] for row in report["vms"] if row["name"] == "zeta"] == ["stopped"]
    [item] = [item for item in report["attention"] if item["vm"] == "agents' VMs"]
    assert (item["level"], item["command"]) == ("todo", "./aw destroy delta,epsilon,gamma"), item


def _six(home, value: int = 6) -> None:
    """agents_vm_cap set to 6 (or value) as a person sets it: room for one VM beside the five."""
    ran = run_aw("settings", "agents_vm_cap", "--value", str(value), home=home)
    assert ran.returncode == 0, ran


def test_a_word_holding_commas_is_counted_as_each_vm_it_names(capped, home) -> None:
    world, _ = capped
    _six(home)
    (several,) = _calls(world, ("deploy", {"names": ["eta,theta"]}))
    assert "eta, theta" in _refused(several, DEFAULT, 6)
    assert _started(world) == []


def test_a_create_under_way_counts_for_the_next_call(capped, home) -> None:
    """Room for one: a deploy held under way, its VM not yet in Proxmox, and the next call refused while it runs."""
    world, _ = capped
    _six(home)
    world.told("hold")
    first, second = _calls(
        world, ("deploy", {"names": ["eta"], "wait_seconds": 1}), ("deploy", {"names": ["theta"], "wait_seconds": 1})
    )
    assert not first.is_error and "still running" in _text(first), _text(first)
    assert "theta" in _refused(second, 6, 6)
    assert len(_started(world)) == 1


def test_one_run_asked_for_two_names_alike_in_lower_case_counts_two(capped, home) -> None:
    """Room for two, and one deploy of Eta and eta held under way: the engine makes both, under one lock, so they are
    two VMs and the next create is refused while the run goes on."""
    world, _ = capped
    _six(home, 7)
    world.told("hold")
    first, second = _calls(
        world,
        ("deploy", {"names": ["Eta,eta"], "wait_seconds": 1}),
        ("deploy", {"names": ["theta"], "wait_seconds": 1}),
    )
    assert not first.is_error and "still running" in _text(first), _text(first)
    assert "theta" in _refused(second, 7, 7)
    assert len(_started(world)) == 1


def test_a_run_that_marks_its_vm_between_the_two_reads_is_counted_in_one(capped, home) -> None:
    """Room for one, and eta held under way: the next call's status read comes before eta is a marked VM, and is held
    on (slow-status) until eta is made and marked and its run ends. The runs are read before status, so eta counts."""
    world, base = capped
    _six(home)
    world.told("hold")
    (first,) = _calls(world, ("deploy", {"names": ["eta"], "wait_seconds": 1}))
    assert not first.is_error and "still running" in _text(first), _text(first)
    (job,) = [each for each in jobs.listed(world.jobs_dir) if jobs.state(each) in mcp_runs.RUNNING]
    (world.control / "slow-status").write_text("marked")

    def made() -> None:
        try:
            _until(lambda: (world.control / "slow-status-reached").exists(), "the status read")
            _pve_vm(base, 9016, "eta")
            recorded(base, (9016,), made_by_agent=True)
            world.told("go")
            _until(lambda: jobs.state(job) not in mcp_runs.RUNNING, "the end of eta's run")
        finally:
            world.told("marked")

    marking = threading.Thread(target=made)
    marking.start()
    try:
        (second,) = _calls(world, ("deploy", {"names": ["theta"], "wait_seconds": 1}))
    finally:
        marking.join()
    assert jobs.state(job) not in mcp_runs.RUNNING
    assert "theta" in _refused(second, 6, 6)
    assert len(_started(world)) == 1


def test_a_create_under_way_beside_a_vm_named_in_another_case_counts(capped, home) -> None:
    """Room for one, and a deploy of Zeta held under way beside the person's zeta: Zeta is a VM of its own, as the
    engine finds a VM by its exact name, and the next create is refused while it runs."""
    world, _ = capped
    _six(home)
    world.told("hold")
    first, second = _calls(
        world, ("deploy", {"names": ["Zeta"], "wait_seconds": 1}), ("deploy", {"names": ["eta"], "wait_seconds": 1})
    )
    assert not first.is_error and "still running" in _text(first), _text(first)
    assert "eta" in _refused(second, 6, 6)
    assert len(_started(world)) == 1


def test_a_name_under_way_in_another_case_is_counted_though_that_run_ends_first(capped, home) -> None:
    """Room for one, eta held under way, and Eta asked: Eta is a VM of its own, counted and refused, though eta's run
    would end (the stand-in's go-at-start) before Eta's run took its lock (slow-start)."""
    world, _ = capped
    _six(home)
    world.told("hold")
    (first,) = _calls(world, ("deploy", {"names": ["eta"], "wait_seconds": 1}))
    assert not first.is_error and "still running" in _text(first), _text(first)
    (job,) = [each for each in jobs.listed(world.jobs_dir) if jobs.state(each) in mcp_runs.RUNNING]
    world.told("go-at-start")
    (world.control / "slow-start").write_text("ended")
    answered = threading.Event()

    def ended() -> None:
        try:
            _until(lambda: answered.is_set() or jobs.state(job) not in mcp_runs.RUNNING, "eta's end or the answer")
        finally:
            world.told("ended")

    releasing = threading.Thread(target=ended)
    releasing.start()
    try:
        (second,) = _calls(world, ("deploy", {"names": ["Eta"], "wait_seconds": 1}))
    finally:
        answered.set()
        releasing.join()
    assert "Eta" in _refused(second, 6, 6)
    assert len(_started(world)) == 1


def test_calls_made_at_once_are_counted_one_after_the_other(capped, home) -> None:
    """Room for one, two deploys sent at once over stdio, each status read ending at one moment so that the two would
    count side by side: the server's one lock lets one start, and the other sees it."""
    world, _ = capped
    _six(home)
    _one_of_two(world, "slow-status")


def test_the_lock_is_held_until_the_run_has_said_its_job(capped, home) -> None:
    """Room for one, two deploys sent at once, and each run's job made no sooner than one moment: the second call's
    reads wait for the first run to say its job, and see it."""
    world, _ = capped
    _six(home)
    _one_of_two(world, "slow-start")


def _one_of_two(world, slow: str) -> None:
    """Two deploys of a held run sent at once over stdio, the stand-in's control slow held until both are in and the
    first has reached it: one is admitted, and the other refused, counting it."""
    world.told("hold")
    raw = Raw(world)
    (world.control / slow).write_text("both-in")
    try:
        asked = [raw.call("deploy", {"names": [name], "wait_seconds": 1}) for name in ("eta", "theta")]
        _until(lambda: (world.control / f"{slow}-reached").exists(), f"the first call's {slow}")
        world.told("both-in")
        found = _answers(raw, asked)
    finally:
        raw.close()
    errors = sorted(bool(found[each]["result"].get("isError")) for each in asked)
    assert errors == [False, True], found
    said = [part.get("text", "") for each in asked for part in found[each]["result"].get("content") or []]
    assert any("are making them, and agents_vm_cap is 6" in text for text in said), said
    assert len(_started(world)) == 1


def test_an_agent_s_run_under_way_on_another_host_counts_there_alone(capped, home) -> None:
    """A deploy held under way on attic, and room for one on the current host: a create here is admitted, the run on
    attic being another host's."""
    world, _ = capped
    _six(home, 0)
    world.told("hold")
    (world.control / "run-host").write_text("attic")
    (elsewhere,) = _calls(world, ("deploy", {"names": ["theta"], "wait_seconds": 1}))
    assert not elsewhere.is_error and "still running" in _text(elsewhere), _text(elsewhere)
    (world.control / "run-host").unlink()
    records = [job.read() for job in jobs.listed(world.jobs_dir)]
    assert [record["host"] for record in records if record["verb"] == "deploy"] == ["attic"], records
    _six(home)
    (here,) = _calls(world, ("deploy", {"names": ["eta"], "wait_seconds": 1}))
    assert not here.is_error and "still running" in _text(here), _text(here)
    assert len(_started(world)) == 2


def _answers(raw: Raw, asked: list[int], within: float = 120) -> dict[int, dict]:
    """The answers to each request asked, in whatever order they come, read within seconds."""
    assert raw.process.stdout is not None
    found: dict[int, dict] = {}
    end = time.monotonic() + within
    while set(found) != set(asked):
        line, newline, rest = raw.read.partition(b"\n")
        if newline:
            raw.read = rest
            message = json.loads(line)
            if message.get("id") in asked:
                found[message["id"]] = message
            continue
        left = end - time.monotonic()
        assert left > 0 and select.select([raw.process.stdout], [], [], left)[0], f"no answer to {asked} in {within} s"
        more = os.read(raw.process.stdout.fileno(), 65536)
        assert more, "the server ended before it answered"
        raw.read += more
    return found


def test_a_cap_that_is_no_whole_number_refuses_naming_the_line_that_shows_it(capped) -> None:
    world, _ = capped
    (world.control / "settings.json").write_text(json.dumps({"settings": [{"name": "agents_vm_cap", "value": "x"}]}))
    (refused,) = _calls(world, ("deploy", {"names": ["eta"]}))
    text = _text(refused)
    assert refused.is_error and _said(Line("settings", {"name": "agents_vm_cap"})) in text, text
    assert _started(world) == [] and _status_hosts(world) == []


def test_only_provision_is_capped_as_a_whole_deploy_is(capped) -> None:
    world, _ = capped
    (provision,) = _calls(world, ("deploy", {"names": ["eta"], "only": "provision"}))
    _refused(provision, DEFAULT, DEFAULT)
    assert _started(world) == []


def test_the_host_aw_host_places_the_names_on_is_the_one_read(capped) -> None:
    """Two hosts, and the names placed on the second: the VMs read are that host's, never the current one's."""
    world, _ = capped
    (world.control / "host.json").write_text(json.dumps(TWO))
    (placed,) = _calls(world, ("deploy", {"names": ["eta"]}))
    assert placed.is_error and "attic" in _text(placed), _text(placed)
    assert _status_hosts(world) == ["attic"]
    assert _started(world) == []
