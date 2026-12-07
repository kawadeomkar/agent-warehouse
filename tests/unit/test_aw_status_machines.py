"""aw status shows the machines machines.yml lists (card J4; lib/claude_vm/cli/status_pool.py's Listed and Hostless,
cli/status_inputs.py's listed and hostless; docs/architecture/engine.md §16.3), against the fake Proxmox on E4's fleet
folder and stand-in machines (tests/unit/aw_machine.py).

Beside the pool's VMs a listed machine is one row more, of kind "machine", every key a VM's row has and its Proxmox ones
null, and every VM's row of kind "vm"; else the report is today's of the tagged fleet (G16's comparison, one
machine added). A machine is read by status's own probe at its own address and account, its host key
checked under its identity in the product's known-hosts file and never by its address, and the VMs' password is never
handed to it; one whose key this computer has not filed is never dialled, and says so with its deploy line. With two
hosts it is read once, by a read of its own. Where no Proxmox host is read - every name a machine's, or a fleet with no
host - nothing is sent to the fake, the exit is today's, and nothing is written but the status cache.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest
from aw_kit import run_aw
from aw_machine import machine, ssh_stand_in
from fleet_fixture import HOST, Template
from harness import REPO, _pve, _pve_requests
from pki import proxmox_pki
from test_aw_status_hosts import OTHER, _current, two  # noqa: F401
from test_aw_status_pool import (
    API_ONLY,
    AW_ALONE,
    FLEET_VMS,
    LISTED,
    TODAY_ALONE,
    _aw,
    _held_apart,
    _plain,
    _report,
    _today,
    _tree,
    _untagged,
    _where_they_part,
    made,  # noqa: F401
)

from claude_vm.cli import status_inputs, status_pool
from claude_vm.fleet import hosts, paths
from claude_vm.ssh import runner
from claude_vm.status import model
from claude_vm.tui import status as view

# The keys a machine's row gives as Proxmox's: null, as no Proxmox lists it.
PROXMOX_KEYS = ("vmid", "node", "status", "cpu", "vcpus", "maxmem", "maxdisk", "config", "created", "api", "drift")


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


def _listed(*machines) -> None:
    """The fleet's machines.yml, listing each stand-in at its address and account."""
    text = "".join(f"{one.name}:\n  address: {one.address}\n  user: {one.account}\n" for one in machines)
    (paths.fleet_dir(paths.home(REPO)) / "machines.yml").write_text(text)


def _known(home: Path) -> Path:
    return home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS


def _keyed(home: Path, one) -> None:
    """one's host key filed under its listed identity in the product's known-hosts file, as J3's first use files it."""
    known = _known(home)
    known.parent.mkdir(parents=True, exist_ok=True)
    with known.open("a") as handle:
        handle.write(f"{runner.listed_identity(one.name)} {one.key}\n")


def _probes(one) -> list[dict]:
    """The calls of the stand-in ssh for one that ran a command: its probes, never a master's check."""
    return [call for call in one.calls() if "-O" not in call["argv"]]


# ------------------------------------------------------------------------------------------ the comparison ----


def test_a_listed_machine_is_one_entry_more_than_today_s_report_and_each_vm_is_of_kind_vm(made, home, tmp_path) -> None:  # noqa: F811
    """G16's comparison with one machine listed: the two reports differ in kind and the machine's entry alone."""
    pi = machine(tmp_path / "machines", "pi")
    _listed(pi)
    # As G16's comparison makes them: beta and gamma made two days ago, as alpha was, and each disk as large as the
    # settings ask.
    for vmid in (9011, 9012):
        _pve(made.base, "PUT", "fake/disk-ctime", vmid=vmid, ctime=int(time.time()) - 2 * 86400)
    for vmid in FLEET_VMS:
        _pve(made.base, "PUT", f"nodes/pve/qemu/{vmid}/resize", disk="scsi0", size="32G")
    today = _today(made, tmp_path, "--json", "--only", API_ONLY)
    assert today.returncode in (0, 1, 2), today.stderr[-2000:]
    _untagged(made)
    new = _report(_aw(made, home, tmp_path, "--json", "--only", API_ONLY))
    old = json.loads(today.stdout)
    _held_apart(made, old, new)
    *vms, listed = new["vms"]
    assert [vm["name"] for vm in vms] == LISTED and {vm["kind"] for vm in vms} == {"vm"}, new["vms"]
    assert listed["kind"] == "machine" and listed["name"] == "pi" and set(listed) == set(vms[0]), listed
    assert [key for key in PROXMOX_KEYS if listed[key] is not None] == [], listed
    assert (listed["mem_source"], listed["key_alias"]) == ("guest", "agent-warehouse-machine-pi"), listed
    assert listed["address"] == pi.address, listed
    new["vms"] = vms
    plain_old, plain_new = _plain(old), _plain(new)
    for plain, (subject, words) in ((plain_old, TODAY_ALONE), (plain_new, AW_ALONE)):
        [alone] = [item for item in plain["attention"] if item["vm"] == subject and words in item["text"]]
        plain["attention"].remove(alone)
    differing = {key for key in plain_new if plain_old.get(key) != plain_new.get(key)}
    assert differing == set(), "\n".join(_where_they_part(plain_old, plain_new))[-4000:]
    assert new["exit"] == old["exit"]


# ------------------------------------------------------------------------------------ beside the fleet's VMs ----


def test_a_machine_is_read_by_the_probe_under_its_identity_and_one_not_keyed_is_never_dialled(
    made,  # noqa: F811
    home,
    tmp_path,
) -> None:
    """pi, keyed here, is read at its own address and port as its own account, its key checked under its identity in
    the product's file, and its sudo asked no password (-n alone); nas, not keyed, is never dialled and says how its
    key is filed. The run's exit is the report's: nas unread."""
    pi, nas = machine(tmp_path / "machines", "pi"), machine(tmp_path / "machines", "nas")
    _listed(pi, nas)
    _keyed(home, pi)
    first = ssh_stand_in(tmp_path / "ssh", [pi, nas])
    ran = _aw(made, home, tmp_path, "--json", "--only", "sign-ins,system,work", first=first)
    report = _report(ran)
    assert ran.returncode == report["exit"] == 2, ran.stderr[-2000:]
    rows = {vm["name"]: vm for vm in report["vms"] if vm["kind"] == "machine"}
    assert list(rows) == ["pi", "nas"], report["vms"]
    read = rows["pi"]
    assert read["ssh"]["reached"] and read["state"] == "running" and read["mem_source"] == "guest", read
    memory = read["ssh"]["system"]["memory"]
    assert (read["mem_total"], read["mem_used"]) == (memory["total"], memory["total"] - memory["available"])
    [probe] = _probes(pi)
    words = probe["argv"]
    assert "HostKeyAlias=agent-warehouse-machine-pi" in words, words
    held = [word for word in words if word.startswith("UserKnownHostsFile=")]
    assert held == [f'UserKnownHostsFile="{_known(home)}"'], words
    assert not [word for word in words if word.startswith("HostKeyAlias=") and pi.address in word], words
    assert [call["outcome"] for call in pi.sudo_calls()] == ["ran"] and not pi.sudo_calls()[0].get("S"), pi.sudo_calls()
    assert nas.calls() == [] and rows["nas"]["state"] == "unknown"
    [said] = [item for item in report["attention"] if item["vm"] == "nas"]
    assert said["level"] == "unread" and "no host key of nas is filed here" in said["text"], said
    assert said["command"].endswith("deploy nas"), said


# ------------------------------------------------------------------------------------------- two hosts ----


def test_with_two_hosts_a_machine_is_read_once_by_a_read_of_its_own(two, home, tmp_path) -> None:  # noqa: F811
    _current(HOST)
    pi = machine(tmp_path / "machines", "pi")
    _listed(pi)
    _keyed(home, pi)
    first = ssh_stand_in(tmp_path / "ssh", [pi])
    ran = run_aw("status", "--json", "--only", "system", home=home, first_on_path=(first,), timeout=180)
    report = json.loads(ran.stdout)
    assert ran.returncode == report["exit"], ran.stderr[-2000:]
    assert len(_probes(pi)) == 1, pi.calls()
    [row] = [vm for vm in report["vms"] if vm["kind"] == "machine"]
    assert (row["name"], row["host"]) == ("pi", status_inputs.LISTED) and row["ssh"]["reached"], row
    assert {one["name"] for one in report["hosts"]} == {HOST, OTHER, status_inputs.LISTED}, report["hosts"]
    assert {vm["host"] for vm in report["vms"] if vm["kind"] == "vm"} == {HOST, OTHER}


# ------------------------------------------------------------------------------- with no Proxmox host read ----


def test_with_no_host_read_nothing_is_sent_to_proxmox_and_the_exit_is_today_s(made, home, tmp_path) -> None:  # noqa: F811
    """Every name a machine's reads no host; nor does a fleet whose hosts are gone. Exit 0 where every machine is read,
    2 where one is not; nothing of the fleet's folder or the home is written but the status cache."""
    pi, nas = machine(tmp_path / "machines", "pi"), machine(tmp_path / "machines", "nas")
    _listed(pi, nas)
    _keyed(home, pi)
    first = ssh_stand_in(tmp_path / "ssh", [pi, nas])
    where = paths.home(REPO)
    sent = len(_pve_requests(tmp_path / "fake"))
    before = _tree(where.root, paths.status_cache(where))
    ran = _aw(made, home, tmp_path, "pi", "--json", "--only", "system", first=first)
    report = _report(ran)
    assert ran.returncode == report["exit"] == 0 and [vm["name"] for vm in report["vms"]] == ["pi"], ran.stderr
    assert report["title"].endswith(" · pi") and report["vms"][0]["ssh"]["reached"], report["title"]
    shutil.move(paths.fleet_dir(where) / "hosts", tmp_path / "hosts-aside")
    ran = _aw(made, home, tmp_path, "--json", "--only", "system", first=first)
    report = _report(ran)
    assert ran.returncode == report["exit"] == 2 and [vm["name"] for vm in report["vms"]] == ["pi", "nas"], ran.stderr
    assert report["title"].endswith(" · 2 machines") and nas.calls() == [], report["title"]
    assert len(_pve_requests(tmp_path / "fake")) == sent
    shutil.move(tmp_path / "hosts-aside", paths.fleet_dir(where) / "hosts")
    assert _tree(where.root, paths.status_cache(where)) == before


# ------------------------------------------------------------------------------------------- in process ----


def _given(home: Path, names=("pi",)) -> status_pool.Listed:
    rows = [
        {"name": name, "identity": runner.listed_identity(name), "address": "192.0.2.60", "repos": None}
        for name in names
    ]
    return status_pool.Listed({"home": home, "known_hosts": "", "machines": rows, "refused": ""})


def test_a_machine_a_pool_lists_by_name_is_machines_yml_s_one_refusal_and_no_row(home, tmp_path) -> None:
    fleet = paths.home(REPO)
    paths.fleet_dir(fleet).mkdir(parents=True, exist_ok=True)
    (paths.fleet_dir(fleet) / "machines.yml").write_text("pi:\n  address: 192.0.2.60\n  user: dev\n")
    listed = _given(fleet)
    listed.against(["alpha", "beta"])
    assert listed.machines and not listed.said()
    landed = listed.rows({"vms": [{"name": "alpha"}], "unmatched": ["pi", "gamma"]})
    assert [vm["name"] for vm in landed["vms"]] == ["alpha", "pi"] and landed["unmatched"] == ["gamma"]
    listed.against(["alpha", "PI"])
    [said] = listed.said()
    assert listed.machines == [] and said["level"] == "unread" and said["vm"] == "machines", said
    assert "pi is the name of a VM of the fleet's" in said["text"], said
    assert listed.rows({"vms": [{"name": "alpha"}]}) == {"vms": [{"name": "alpha"}]}


def test_a_machine_s_row_has_no_proxmox_half_and_its_vmid_is_drawn_as_a_dash(home) -> None:
    row = status_pool.Listed._row(
        {"name": "pi", "identity": runner.listed_identity("pi"), "address": "192.0.2.60", "repos": ["a/b"]}
    )
    system = {"memory": {"total": 4 << 30, "available": 1 << 30}, "uptime": 120, "load": [0.1, 0.1, 0.1]}
    vm = {"name": "alpha", "vmid": 9010, "read": True, "status": "running", "address": "192.0.2.9", "kind": "vm"}
    fleet = {"settings": {"editor_name": "VS Code", "sections": ["vms", "system"]}, "vms": [vm, row]}
    found = {"localhost": {"fleet": fleet}, "pi": {"ssh": {"reached": True, "system": system}}}
    report = model.status_report(found, commands=model.LINE_LIMIT)
    read = report["vms"][1]
    assert (read["state"], read["mem_source"]) == ("running", "guest"), read
    assert (read["mem_used"], read["mem_total"]) == (3 << 30, 4 << 30), read
    assert read["needs_ssh"] and read["alias"] is None and read["uptime"] == 120 and read["own_repos"] == ["a/b"]
    assert [item for item in report["attention"] if item["vm"] == "pi"] == [], report["attention"]
    assert "1 VM, 1 machine" in report["title"]
    drawn = [line for line in view.status_text(report).splitlines() if " pi " in line]
    assert drawn and drawn[0].lstrip().startswith("-"), drawn
