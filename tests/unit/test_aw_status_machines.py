"""aw status shows the machines machines.yml lists (card J4; lib/claude_vm/cli/status_pool.py's Listed and Hostless,
cli/status_inputs.py's listed and hostless; docs/architecture/engine/3-cli.md §16.3), against the fake Proxmox on E4's
fleet folder and stand-in machines (tests/unit/aw_machine.py).

Beside the pool's VMs a listed machine is one row more, of kind "machine", every key a VM's row has and its Proxmox ones
null, and every VM's row of kind "vm"; else the report is aw's own of the fleet with no machine listed. A machine is
read by status's own probe at its own address and account, its host key checked under its identity in the product's
known-hosts file and never by its address, and the VMs' password is never handed to it; one whose key this computer has
not filed is never dialled, and says so with its deploy line. With two hosts it is read once, by a read of its own.
Where no Proxmox host is read - every name a machine's, or a fleet with no host - nothing is sent to the fake, the exit
is 0, or 2 where a machine is unread, and nothing is written but the status cache.
"""

from __future__ import annotations

import base64
import datetime
import json
import os
import re
import shutil
import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import run_aw
from aw_machine import _made_up_key, machine, ssh_stand_in
from fleet_fixture import HOST, Template
from harness import REPO, _pve, _pve_requests, load_module
from pki import proxmox_pki
from test_aw_status_hosts import OTHER, _current, two  # noqa: F401
from test_aw_status_pool import API_ONLY, LISTED, _aw, _report, _tree, made  # noqa: F401
from test_status import PROMISED_KEYS

from claude_vm.cli import status, status_inputs, status_pool
from claude_vm.engine import adoption, configure
from claude_vm.fleet import hosts, paths, sealed, vaultkey
from claude_vm.fleet import record as fleet_record
from claude_vm.guest import keys as guest_keys
from claude_vm.guest import marker
from claude_vm.guest.helper import marker as helper_marker
from claude_vm.runs import children
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.status import engine, found, lines, model, reach
from claude_vm.status import hosts as status_hosts
from claude_vm.tui import status as view

# A fleet's ID, as fleet.json holds one.
FLEET_ID = "11111111-2222-4333-8444-555555555555"
# The VMs' password, put in the vault where a test asks that a machine never be handed it.
PASSWORD = "unit-test-vm-password"
# The keys a machine's row has that a VM's has not: the account and port it is reached at.
OWN_KEYS = {"user", "port"}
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


def _listed(*machines, ports: dict[str, int] | None = None) -> None:
    """The fleet's machines.yml, listing each stand-in at its address and account, and at its port of ports."""
    ports = ports or {}
    text = "".join(
        f"{one.name}:\n  address: {one.address}\n  user: {one.account}\n"
        + (f"  port: {ports[one.name]}\n" if one.name in ports else "")
        for one in machines
    )
    (paths.fleet_dir(paths.home(REPO)) / "machines.yml").write_text(text)


def _known(home: Path) -> Path:
    return home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS


def _keyed(home: Path, one) -> None:
    """one's host key filed under its listed identity in the product's known-hosts file, as J3's first use files it."""
    known = _known(home)
    known.parent.mkdir(parents=True, exist_ok=True)
    with known.open("a") as handle:
        handle.write(f"{runner.listed_identity(one.name)} {one.key}\n")


def _marked(one, data: bytes = b"") -> Path:
    """one's adoption marker under slash/, data in it where given, at J5's write's mode (0644) whatever the umask: this
    account owns it, as the stand-in's probe takes for root (aw_machine.py's STATUS_PROBE)."""
    at = one.directory / "slash" / marker.PATH.lstrip("/")
    at.parent.mkdir(parents=True, exist_ok=True)
    if data:
        at.write_bytes(data)
        at.chmod(0o644)
    return at


def _aliased(home: Path, *names: str) -> None:
    """The managed SSH config holding a block of each of names as J12's aliases write a listed machine's: recording the
    listed machines' origin and this fleet's ID."""
    fleet = fleet_record.read(paths.home(REPO))
    assert fleet is not None
    path = home.joinpath(*hosts.ALIASES)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(_block(name, status_inputs.LISTED, fleet.fleet) for name in names))


def _block(name: str, origin: str, fleet: str = "") -> str:
    """A block of the managed SSH config, as engine/aliases.py's put and body write one."""
    recorded = f"# origin: {origin}\n" + (f"# fleet: {fleet}\n" if fleet else "")
    return f"# BEGIN agent-warehouse: {name}\n{recorded}Host {name}\n    User me\n# END agent-warehouse: {name}\n"


def _probes(one) -> list[dict]:
    """The calls of the stand-in ssh for one that ran a command: its probes, never a master's check."""
    return [call for call in one.calls() if "-O" not in call["argv"]]


# ------------------------------------------------------------------------------------------ the comparison ----


# The keys that differ between two reports of one fleet read moments apart, each with why: dropped from both before
# they are compared.
MOMENT = {
    "now": "the moment each run read at",
    "read_at": "the moment each run read at",
    "known_at": "the run's own time",
    "title": "names the moment each run read at",
    "uptime": "grows between the two runs",
    "created_ago": "grows between the two runs",
    "built_ago": "grows between the two runs",
}


def _steady(value):
    """value with MOMENT's keys dropped, at every depth."""
    if isinstance(value, dict):
        return {key: _steady(one) for key, one in value.items() if key not in MOMENT}
    if isinstance(value, list):
        return [_steady(one) for one in value]
    return value


def _where_they_part(alone, listed, at: str = "") -> list[str]:
    """Each place the two reports differ, by its path, with each side's value cut short."""
    if isinstance(alone, dict) and isinstance(listed, dict):
        keys = sorted({*alone, *listed})
        return [line for key in keys for line in _where_they_part(alone.get(key), listed.get(key), f"{at}.{key}")]
    if isinstance(alone, list) and isinstance(listed, list) and len(alone) == len(listed):
        pairs = enumerate(zip(alone, listed, strict=True))
        return [line for i, (one, other) in pairs for line in _where_they_part(one, other, f"{at}[{i}]")]
    return [] if alone == listed else [f"{at}: alone {str(alone)[:300]} / listed {str(listed)[:300]}"]


def test_a_listed_machine_is_one_entry_more_than_the_fleet_s_report_and_each_vm_is_of_kind_vm(
    made,  # noqa: F811
    home,
    tmp_path,
) -> None:
    """One machine listed: the report is aw's own of the fleet with none listed but for the machine's entry, of kind
    machine with every key the report promises a VM and its Proxmox ones null, and every VM's of kind vm. Card J12a: the
    vms section reads the machine, as its row is its probe's, and its alias of this fleet's is found."""
    # beta and gamma made two days ago, as alpha was (harness.fake_fleet): a VM made just now has a point of its day
    # more for each minute it lives, and the two reports are read moments apart, often a minute apart.
    for vmid in (9011, 9012):
        _pve(made.base, "PUT", "fake/disk-ctime", vmid=vmid, ctime=int(time.time()) - 2 * 86400)
    pi = machine(tmp_path / "machines", "pi")
    _keyed(home, pi)
    _aliased(home, "pi")
    # Card J21: adopted, and its first whole configure done, so its marker says nothing for status to say.
    ours = fleet_record.read(paths.home(REPO))
    assert ours is not None
    _marked(pi, marker.render("pi", datetime.date(2026, 12, 16), ours.fleet, configured=datetime.date(2026, 12, 16)))
    first = ssh_stand_in(tmp_path / "ssh", [pi])
    alone = _report(_aw(made, home, tmp_path, "--json", "--only", API_ONLY, first=first))
    _listed(pi)
    ran = _aw(made, home, tmp_path, "--json", "--only", API_ONLY, first=first)
    new = _report(ran)
    assert set(PROMISED_KEYS["report"]) <= set(new), sorted(set(PROMISED_KEYS["report"]) - set(new))
    *vms, listed = new["vms"]
    assert [vm["name"] for vm in vms] == LISTED and {vm["kind"] for vm in vms} == {"vm"}, new["vms"]
    assert listed["kind"] == "machine" and listed["name"] == "pi" and set(listed) == set(vms[0]) | OWN_KEYS, listed
    assert set(PROMISED_KEYS["vm"]) <= set(listed), sorted(set(PROMISED_KEYS["vm"]) - set(listed))
    assert [key for key in PROXMOX_KEYS if listed[key] is not None] == [], listed
    assert (listed["mem_source"], listed["key_alias"]) == ("guest", "agent-warehouse-machine-pi"), listed
    assert listed["address"] == pi.address, listed
    assert (listed["state"], listed["needs_ssh"], listed["alias"]) == ("running", True, True), listed
    assert listed["ssh"]["reached"], listed
    assert listed["mem_total"] == listed["ssh"]["system"]["memory"]["total"] and len(_probes(pi)) == 1, listed
    new["vms"] = vms
    steady_alone, steady_new = _steady(alone), _steady(new)
    differing = {key for key in {*steady_alone, *steady_new} if steady_alone.get(key) != steady_new.get(key)}
    assert differing == set(), "\n".join(_where_they_part(steady_alone, steady_new))[-4000:]
    assert ran.returncode == new["exit"] == alone["exit"], ran.stderr[-2000:]


# ------------------------------------------------------------------------------------ beside the fleet's VMs ----


def test_a_machine_is_read_by_the_probe_under_its_identity_and_one_not_keyed_is_never_dialled(
    made,  # noqa: F811
    home,
    tmp_path,
) -> None:
    """pi, keyed here, is read at its own address and port (2222, its row's too) as its own account, status's strict
    options first, its key checked under its identity in the product's file; the vault holds the VMs' password and
    pi's sudo asks one, yet it is asked with -n alone and given none. nas, not keyed, is never dialled and says how its
    key is filed. The run's exit is the report's: nas unread. Card J19: a key line of pi's authorized_keys2 that no list
    names is said by its fingerprint and file, in one line with deploy --remove-key's form, every file as it was. Card
    J19a: read as its account alone, pi's sshd does not say which files it reads, so the third its sshd_config names is
    not read, and the line says only the two default files were. Card J7e: pi's marker, this fleet's with no configured
    line, is read by the probe as its account and said unfinished, with aw deploy pi."""
    pi = machine(tmp_path / "machines", "pi", account="me", sudo_password=PASSWORD)
    nas = machine(tmp_path / "machines", "nas")
    _listed(pi, nas, ports={"pi": 2222})
    _keyed(home, pi)
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(32)
    stray = f"ssh-ed25519 {base64.b64encode(blob).decode()}"
    (pi.home / ".ssh").mkdir(mode=0o700, exist_ok=True)
    (pi.home / ".ssh" / "authorized_keys2").write_text(f"# the owner's\n{stray} left behind\n")
    (pi.directory / "authorized-keys-file").write_text(".ssh/authorized_keys .ssh/authorized_keys2 .ssh/third\n")
    (pi.home / ".ssh" / "third").write_text(f"{_made_up_key()} unseen\n")
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in (pi.home / ".ssh").iterdir()}
    where = paths.home(REPO)
    ours = fleet_record.read(where)
    assert ours is not None
    _marked(pi, marker.render("pi", datetime.date(2026, 12, 16), ours.fleet))
    sealed.put(where, vaultkey.open(where, key_file="", key_command=()), "vm_password", Secret(PASSWORD))
    first = ssh_stand_in(tmp_path / "ssh", [pi, nas])
    ran = _aw(made, home, tmp_path, "--json", "--only", "access,sign-ins,system,work", first=first)
    report = _report(ran)
    assert ran.returncode == report["exit"] == 2, ran.stderr[-2000:]
    rows = {vm["name"]: vm for vm in report["vms"] if vm["kind"] == "machine"}
    assert list(rows) == ["pi", "nas"], report["vms"]
    read = rows["pi"]
    assert read["ssh"]["reached"] and read["state"] == "running" and read["mem_source"] == "guest", read
    assert (read["user"], read["port"]) == ("me", 2222), read
    memory = read["ssh"]["system"]["memory"]
    assert (read["mem_total"], read["mem_used"]) == (memory["total"], memory["total"] - memory["available"])
    # Its sudo refused with -n and no password to hand, the probe runs again as its account alone (status/reach.py).
    probes = _probes(pi)
    assert len(probes) == 2, probes
    for words in (probe["argv"] for probe in probes):
        assert words[:4] == ["-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no"], words
        assert [words[at + 1] for at, word in enumerate(words) if word == "-p"] == ["2222"], words
        assert "HostKeyAlias=agent-warehouse-machine-pi" in words, words
        held = [word for word in words if word.startswith("UserKnownHostsFile=")]
        assert held == [f'UserKnownHostsFile="{_known(home)}"'], words
        assert not [word for word in words if word.startswith("HostKeyAlias=") and pi.address in word], words
    asked = pi.sudo_calls()
    assert asked and all(call["n"] and not call["S"] and not call["read"] for call in asked), asked
    assert PASSWORD not in json.dumps(pi.calls()) + ran.stdout + ran.stderr
    assert nas.calls() == [] and rows["nas"]["state"] == "unknown"
    [said] = [item for item in report["attention"] if item["vm"] == "nas"]
    assert said["level"] == "unread" and "no host key of nas is filed here" in said["text"], said
    # Review 493's F5: what the next deploy asks, since a run with no terminal or an agent's never dials it.
    way = "the line beside this files it: unasked from the fleet's vault where that keeps it, else at a terminal alone"
    assert f"so its SSH sections are not read; {way}, which shows its key's fingerprint" in said["text"], said
    assert said["text"].endswith("and asks before it adopts nas where no marker names this fleet"), said
    assert said["command"].endswith("deploy nas"), said
    fingerprint = guest_keys.parsed(stray).fingerprint
    keys = read["ssh"]["keys"]
    assert keys["unlisted"] == [{"file": ".ssh/authorized_keys2", "fingerprint": fingerprint}] and keys["defaults"], (
        keys
    )
    # The probe was not root (sudo refused it), so no line says sshd failed (review 508's M1).
    assert "sshd_said" not in keys and not [
        item for item in report["attention"] if "could not be asked" in item["text"]
    ]
    [named] = [item for item in report["attention"] if item["vm"] == "pi" and "no list names" in item["text"]]
    assert (
        f"{fingerprint} in .ssh/authorized_keys2); only .ssh/authorized_keys and .ssh/authorized_keys2 were read"
        in named["text"]
        and "deploy pi --only configure --remove-key <" in (named["text"])
    ), named
    assert (pi.directory / "sshd.log").read_text().splitlines()[:2] == ["-T", "-C"]
    [left] = [item for item in report["attention"] if item["vm"] == "pi" and "every part" in item["text"]]
    assert left["level"] == "todo" and left["command"].endswith("/aw deploy pi") and read["unfinished"] is True, left
    assert rows["nas"]["unfinished"] is False, rows["nas"]
    after = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in (pi.home / ".ssh").iterdir()}
    assert after == before


def test_each_marker_a_run_refuses_is_said_on_its_machine_as_a_problem_with_the_deploy_that_takes_it(
    made,  # noqa: F811
    home,
    tmp_path,
) -> None:
    """Card J21, through the program over stand-in machines, one in each state X77 found status silent on: a link at
    the marker's name (to this fleet's own), a file the account may not read (root's 0600, read as an account), another
    fleet's, a folder, and bad content. Each is a problem of its machine's with its reason or the other fleet's ID, and
    its way out the deploy that takes it; the report ends 1, never nothing wrong, and never says a byte of a marker."""
    ours = fleet_record.read(paths.home(REPO))
    assert ours is not None
    mine = marker.render("pi", datetime.date(2026, 12, 16), ours.fleet)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_bytes(mine)
    planted = {
        "link": lambda one: _marked(one).symlink_to(elsewhere),
        "shut": lambda one: _marked(one, mine).chmod(0),
        "other": lambda one: _marked(one, marker.render("other", datetime.date(2026, 12, 16), OTHERS)),
        "folder": lambda one: _marked(one).mkdir(),
        "bad": lambda one: _marked(one, b"the-bytes-of-a-bad-marker\n"),
    }
    machines = [machine(tmp_path / "machines", name) for name in planted]
    _listed(*machines)
    for one in machines:
        _keyed(home, one)
        planted[one.name](one)
    first = ssh_stand_in(tmp_path / "ssh", machines)
    ran = _aw(made, home, tmp_path, *planted, "--json", "--only", "vms", first=first)
    report = _report(ran)
    assert ran.returncode == report["exit"] == 1, ran.stderr[-2000:]
    rows = {vm["name"]: vm["ssh"]["marker"] for vm in report["vms"] if vm["kind"] == "machine"}
    assert rows == {
        "link": {"state": "unreadable", "reason": "link"},
        "shut": {"state": "unreadable", "reason": "permission"},
        "other": {"state": "other-fleet", "fleet": OTHERS, "controller": "none"},
        "folder": {"state": "unreadable", "reason": "directory"},
        "bad": {"state": "unreadable", "reason": "content"},
    }, rows
    said = {item["vm"]: item for item in report["attention"] if item["vm"] in planted and "marker" in item["text"]}
    words = {
        "link": "its marker cannot be read (link)",
        "shut": "its marker cannot be read (permission)",
        "other": f"its marker names fleet {OTHERS}, another fleet's",
        "folder": f"a directory stands where its marker goes, {marker.PATH}",
        "bad": "its marker cannot be read (content)",
    }
    for name, text in words.items():
        item = said[name]
        assert item["level"] == "problem" and text in item["text"] and f"/aw deploy {name} " in item["command"], item
    assert "the-bytes-of-a-bad-marker" not in ran.stdout + ran.stderr
    assert report["counts"]["problem"] == len(planted), report["counts"]


def test_a_machine_is_read_where_proxmox_refuses_and_is_not_where_the_pool_lists_its_name(
    made,  # noqa: F811
    home,
    tmp_path,
) -> None:
    """With the pool's listing refused, pi is read all the same, by SSH alone; with a member of the pool named pi,
    machines.yml's one refusal is said and pi is neither a row nor dialled."""
    pi = machine(tmp_path / "machines", "pi")
    _listed(pi)
    _keyed(home, pi)
    first = ssh_stand_in(tmp_path / "ssh", [pi])
    for _ in range(4):
        _pve(made.base, "PUT", "fake/refuse", suffix="cluster/resources", methods="GET")
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "system", first=first))
    [row] = [vm for vm in report["vms"] if vm["kind"] == "machine"]
    assert row["name"] == "pi" and row["ssh"]["reached"] and len(_probes(pi)) == 1, report["attention"]
    _pve(made.base, "PUT", "nodes/pve/qemu/9010/config", name="pi")
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "system", first=first))
    assert [vm for vm in report["vms"] if vm["kind"] == "machine"] == [] and len(_probes(pi)) == 1, report["vms"]
    [said] = [item for item in report["attention"] if item["vm"] == "machines"]
    assert "pi is the name of a VM of the fleet's" in said["text"], said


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


def test_with_two_hosts_the_vault_s_key_is_handed_to_each_host_s_read_and_never_the_machines(monkeypatch) -> None:
    """The machines' own read opens no vault: its standard input is empty, each host's carries the key."""
    handed: dict[str, bytes] = {}

    def started(argv, _env, _where, reading):
        handed[argv[argv.index("--host") + 1]] = os.read(reading, 64)

    def each(_opts, every, start, _program, _note):
        for host in every:
            start(host)
        return 0

    monkeypatch.setattr(children, "start_read", started)
    monkeypatch.setattr(status_hosts, "run", each)
    every = [{"name": name, "current": False, "problem": ""} for name in (HOST, OTHER, status_inputs.LISTED)]
    assert status._across(status_inputs.Opts(), every, Secret("the-key")) == 0
    assert handed == {HOST: b"the-key", OTHER: b"the-key", status_inputs.LISTED: b""}


# ------------------------------------------------------------------------------- with no Proxmox host read ----


def test_with_no_host_read_nothing_is_sent_to_proxmox_and_the_exit_is_today_s(made, home, tmp_path) -> None:  # noqa: F811
    """Every name a machine's reads no host; nor does a fleet whose hosts are gone. Exit 0 where every machine is read,
    2 where one is not; nothing of the fleet's folder or the home is written but the status cache. Card J12a: the vms
    section alone reads a machine, its alias of this fleet's is found, and no template is said."""
    pi, nas = machine(tmp_path / "machines", "pi"), machine(tmp_path / "machines", "nas")
    _listed(pi, nas)
    _keyed(home, pi)
    _aliased(home, "pi")
    first = ssh_stand_in(tmp_path / "ssh", [pi, nas])
    where = paths.home(REPO)
    sent = len(_pve_requests(tmp_path / "fake"))
    before = _tree(where.root, paths.status_cache(where))
    ran = _aw(made, home, tmp_path, "pi", "--json", "--only", "vms", first=first)
    report = _report(ran)
    assert ran.returncode == report["exit"] == 0 and [vm["name"] for vm in report["vms"]] == ["pi"], ran.stderr
    assert report["title"].endswith(" · pi") and report["vms"][0]["ssh"]["reached"], report["title"]
    assert report["vms"][0]["state"] == "running" and report["vms"][0]["alias"] is True, report["vms"]
    assert report["template"] == {} and report["settings"]["aliases_enabled"], report["template"]
    shutil.move(paths.fleet_dir(where) / "hosts", tmp_path / "hosts-aside")
    ran = _aw(made, home, tmp_path, "--json", "--only", "system", first=first)
    report = _report(ran)
    assert ran.returncode == report["exit"] == 2 and [vm["name"] for vm in report["vms"]] == ["pi", "nas"], ran.stderr
    assert report["title"].endswith(" · 2 machines") and nas.calls() == [], report["title"]
    assert [vm["alias"] for vm in report["vms"]] == [True, False], report["vms"]
    assert len(_pve_requests(tmp_path / "fake")) == sent
    shutil.move(tmp_path / "hosts-aside", paths.fleet_dir(where) / "hosts")
    assert _tree(where.root, paths.status_cache(where)) == before


# ------------------------------------------------------------------------------------------- in process ----


def test_a_read_of_the_machines_alone_is_a_reader_whose_sends_reads_no_proxmox(home) -> None:
    """Hostless gives the GET every reader gives (status/engine.py's Proxmox takes one, never None), and a run that
    reads no Proxmox host never asks it: each path it is handed is said unread, with why."""
    reader = status_pool.Hostless(_given(home))
    assert not reader.reads_proxmox()
    assert reader.sends()("/cluster/resources?type=vm") == {
        "status": -1,
        "msg": "",
        "unread": "this run reads no Proxmox host",
        "way": "",
    }


def _given(home: Path, names=("pi",)) -> status_pool.Listed:
    rows = [
        {
            "name": name,
            "identity": runner.listed_identity(name),
            "address": "192.0.2.60",
            "user": "me",
            "port": 22,
            "repos": None,
        }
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
    row = _row()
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
    drawn = [line for line in view.status_text(report, lines=status_inputs.lines("")).splitlines() if " pi " in line]
    assert drawn and drawn[0].lstrip().startswith("-"), drawn


def _row(port: int = 22) -> dict:
    """pi's row as Listed gives it: reached as me, an account other than the fleet's vm_user (dev), at port."""
    one = {"name": "pi", "identity": runner.listed_identity("pi"), "address": "192.0.2.60", "repos": ["a/b"]}
    return status_pool.Listed._row({**one, "user": "me", "port": port})


SHELL = "ssh -p 2222"
# aw's settings, as cli/status_inputs.py gives them: its lines, the fleet's vm_user and the product's known-hosts file.
AW_SETTINGS = {
    "sections": ["vms", "system"],
    "editor_name": "VS Code",
    "vm_user": "dev",
    "known_hosts": "/k",
    "lines": {"ssh_config": "aw deploy --only ssh-config"},
}
CHECK = "check that pi is on, and that its sshd runs"
FAILED = {"LoadState": "loaded", "ActiveState": "failed", "SubState": "failed"}
# Each line a machine's SSH half says in its own words (status/model.py's MACHINE_LINES), never a VM's: by what its
# probe gave, a word of the line, and the line's command whole.
LINES = {
    "denied": (
        {"unreachable": "me@192.0.2.60: Permission denied (publickey).", "refusal": "denied"},
        "refused this machine's SSH key as me",
        "check the authorized_keys of me on pi against the key this machine offers",
    ),
    "timeout": (
        {"unreachable": "ssh: connect to host 192.0.2.60 port 2222: timed out", "refusal": "timeout"},
        "",
        CHECK,
    ),
    "refused": (
        {"unreachable": "ssh: connect to host 192.0.2.60: Connection refused", "refusal": "refused"},
        "",
        CHECK,
    ),
    "no route": ({"unreachable": "ssh: connect to host 192.0.2.60 port 2222: No route to host"}, "", ""),
    "unknown": ({"unreachable": "Host key verification failed.", "refusal": "unknown"}, "holds no SSH host key", ""),
    "reboot": ({"reached": True, "system": {"reboot_required": True}}, "waits for a reboot", "restart it"),
    "reboot, busy": (
        {"reached": True, "system": {"reboot_required": True, "claude": 1}},
        "waits for a reboot",
        "restart it once they are done",
    ),
    "unfinished": (
        {"reached": True, "unfinished": True},
        "no deploy of it in this fleet has yet run every part, so a deploy with --tags refuses it",
        "aw deploy pi",
    ),
    "security": (
        {"reached": True, "system": {"security": 2}},
        "2 security upgrades",
        f"{SHELL} -t me@192.0.2.60 sudo apt-get upgrade",
    ),
}


@pytest.mark.parametrize(("ssh", "words", "command"), list(LINES.values()), ids=list(LINES))
def test_a_machine_s_lines_name_its_own_account_and_port_never_proxmox_or_a_configure(ssh, words, command) -> None:
    settings = {**AW_SETTINGS, "direct_route": True}
    fleet = {"settings": settings, "vms": [_row(port=2222)]}
    report = model.status_report({"localhost": {"fleet": fleet}, "pi": {"ssh": ssh}}, commands=model.LINE_LIMIT)
    [said] = [item for item in report["attention"] if item["vm"] == "pi"]
    assert words in said["text"] and said["command"] == command, said
    assert not {"Proxmox", "configure", "dev@", "VM"} & set(f"{said['text']} {said['command']}".split()), said


PROBE = load_module("lib/claude_vm/guest/helper/status_probe.py", "status_probe_of_machines", register=False)


def test_the_probe_reads_the_marker_as_j5_s_helper_does_answer_for_answer(tmp_path, monkeypatch) -> None:
    # Card J21 (review 529's L3 before it): the probe's read of a listed machine's marker is a copy of J5's helper's
    # (guest/helper/marker.py's read), which the probe cannot carry beside its writer: each stand-in at the marker's
    # name gets the same answer from both, reason for reason, and the one written here. Owned by this account in place
    # of root, as the helper's STAND_IN owner is; a file it may not open (0) stands for root's own 0600, as an account.
    assert PROBE.MARKER_MOST == marker.MOST == helper_marker.MOST
    assert PROBE.MARKER_KINDS == helper_marker.KINDS
    assert PROBE.MARKER_READING == helper_marker.READING
    assert not PROBE.MARKER_READING & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
    owner = (os.getuid(), os.getgid())
    monkeypatch.setattr(PROBE, "MARKER_OWNER", owner[0])
    text = marker.render("pi", datetime.date.today(), "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b")
    (tmp_path / "elsewhere").write_bytes(text)

    def shut(at: Path) -> None:
        at.write_bytes(text)
        at.chmod(0)

    def shared(at: Path) -> None:
        at.write_bytes(text)
        at.chmod(0o664)

    def coded(data: bytes) -> dict:
        return {"state": "present", "data": base64.b64encode(data).decode("ascii")}

    def unreadable(reason: str) -> dict:
        return {"state": "unreadable", "reason": reason}

    cases = {
        "absent": (lambda at: None, {"state": "absent"}),
        "marker": (lambda at: at.write_bytes(text), coded(text)),
        "edge": (lambda at: at.write_bytes(b"x" * marker.MOST), coded(b"x" * marker.MOST)),
        "content": (lambda at: at.write_bytes(b"hello\n"), coded(b"hello\n")),
        "big": (lambda at: at.write_bytes(b"x" * (marker.MOST + 1)), unreadable("too-big")),
        "link": (lambda at: at.symlink_to(tmp_path / "elsewhere"), unreadable("link")),
        "fifo": (lambda at: os.mkfifo(at), unreadable("fifo")),
        "folder": (lambda at: at.mkdir(), unreadable("directory")),
        "shared": (shared, unreadable("not-root-only")),
        "shut": (shut, unreadable("permission")),
        "in the way": (lambda at: None, unreadable("not-a-regular-file")),
    }
    previous = os.umask(0o022)
    try:
        for name, (put, wanted) in cases.items():
            root = tmp_path / name.replace(" ", "-")
            at = root / marker.PATH.lstrip("/")
            if name == "in the way":
                at.parent.parent.mkdir(parents=True)
                at.parent.write_text("a file where the marker's folder goes\n")
            else:
                at.parent.mkdir(parents=True)
            put(at)
            assert PROBE.adopted(str(at)) == helper_marker.read(str(root), owner) == wanted, name
    finally:
        os.umask(previous)


# Card J21: the fleet's ID, another's and a controller's, and the marker's bytes of each, as J6's table classes them.
MINE, OTHERS, HOLDER = (
    "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b",
    "0b9e8d7c-6f5a-4b3c-9d2e-1f0a9b8c7d6e",
    "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
)
DAY = datetime.date(2026, 12, 16)


def _held_by(fleet: str, controller: str) -> bytes:
    return f"adopted as pi on {DAY}\nfleet={fleet}\ncontroller={controller}\n".encode("ascii")


def _answer(data: bytes) -> dict:
    return {"state": "present", "data": base64.b64encode(data).decode("ascii")}


WORDS = "it carries no marker, so it is not adopted into this fleet"
ADOPTS = "aw deploy pi at a terminal asks before it adopts it, and aw deploy pi --adopt adopts it with nobody there"
TAKES = "aw deploy pi at a terminal takes it from that controller once you type pi"
REPLACES = "aw deploy pi at a terminal replaces it once you type pi"
BY_HAND = "remove that by hand, then aw deploy pi at a terminal asks before it adopts it"
# Each marker's answer from the probe: what status/found.py's held says of it, and its line - its level, its words and
# its way - or none.
HELD = {
    "absent": ({"state": "absent"}, {"state": "absent"}, ("todo", WORDS, ADOPTS)),
    "this fleet's, finished": (
        _answer(marker.render("pi", DAY, MINE, configured=DAY)),
        {"state": "this-fleet", "unfinished": False},
        None,
    ),
    "this fleet's, unfinished": (
        _answer(marker.render("pi", DAY, MINE)),
        {"state": "this-fleet", "unfinished": True},
        ("todo", "no deploy of it in this fleet has yet run every part", "aw deploy pi"),
    ),
    "another fleet's": (
        _answer(marker.render("pi", DAY, OTHERS)),
        {"state": "other-fleet", "fleet": OTHERS, "controller": "none"},
        (
            "problem",
            f"its marker names fleet {OTHERS}, another fleet's, so this fleet's runs refuse it",
            "aw deploy pi at a terminal takes it from that fleet once you type pi, and aw deploy pi --adopt with"
            " nobody there",
        ),
    ),
    "a controller's of this fleet": (
        _answer(_held_by(MINE, HOLDER)),
        {"state": "controller", "fleet": MINE, "controller": HOLDER},
        ("problem", f"its marker names a controller, {HOLDER}, which holds it", TAKES),
    ),
    "a controller's of another": (
        _answer(_held_by(OTHERS, HOLDER)),
        {"state": "controller", "fleet": OTHERS, "controller": HOLDER},
        ("problem", f"its marker names a controller, {HOLDER}, which holds it", TAKES),
    ),
    "bad content": (
        _answer(b"hello\n"),
        {"state": "unreadable", "reason": "content"},
        ("problem", "its marker cannot be read (content): a newer release may have written it", REPLACES),
    ),
    **{
        f"unreadable, {reason}": (
            {"state": "unreadable", "reason": reason},
            {"state": "unreadable", "reason": reason},
            ("problem", f"its marker cannot be read ({reason}), so this fleet's runs refuse it", REPLACES),
        )
        for reason in sorted(marker.REASONS - {"directory", "not-a-regular-file"})
    },
    "a folder": (
        {"state": "unreadable", "reason": "directory"},
        {"state": "unreadable", "reason": "directory"},
        ("problem", f"a directory stands where its marker goes, {marker.PATH}", BY_HAND),
    ),
    "not a folder on its way": (
        {"state": "unreadable", "reason": "not-a-regular-file"},
        {"state": "unreadable", "reason": "not-a-regular-file"},
        ("problem", f"something that is not a folder stands on the way to its marker, {marker.PATH}", BY_HAND),
    ),
}


def test_a_listed_machine_s_marker_says_j6_s_state_and_each_state_a_run_refuses_is_a_line_of_its_own() -> None:
    # Card J21 (X77's gap: status said nothing is wrong of a marker every run refused): what the probe read, through
    # status/found.py's held, is J6's state of it (adoption.state_of, by guest/marker.py's state, read_line deploy's
    # own), with what a person is shown and never a byte of it; each state a run refuses is a line of the machine's,
    # the deploy that takes it its way, no marker and this fleet's unfinished one a thing to do and every other a
    # problem (exit 1); this fleet's finished marker, none. No fleet's ID, or an answer of no such shape, says nothing.
    assert marker.STATES == tuple(adoption.State)
    assert set(model.MARKER_LINES) == {*marker.STATES, marker.CONTENT, *adoption.IN_THE_WAY} - {marker.THIS}
    settings = {"fleet_id": MINE, "claude": {}, "github": {}, "tailscale": {}, "projects_dir": "", "vpn": "off"}
    fleet = {"settings": {**AW_SETTINGS, "direct_route": True}, "vms": [_row()]}
    for name, (answer, held, line) in HELD.items():
        read = marker.read_line(answer)
        assert found.held(answer, MINE) == held and held["state"] == adoption.state_of(MINE, read), name
        part = found.ssh_found({"user": {"adopted": answer}, "root": {}}, settings, "pi", "pi", (), False)
        assert (part["marker"], part["unfinished"]) == (held, held.get("unfinished", False)), name
        assert "hello" not in json.dumps(part["marker"]) and "data" not in part["marker"], name
        ssh = {"reached": True, "marker": held, "unfinished": part["unfinished"]}
        report = model.status_report({"localhost": {"fleet": fleet}, "pi": {"ssh": ssh}}, commands=model.LINE_LIMIT)
        said = [(item["level"], item["text"], item["command"]) for item in report["attention"] if item["vm"] == "pi"]
        if line is None:
            assert said == [] and report["exit"] == 0, (name, said)
            continue
        [(level, text, command)] = said
        assert (level, command) == line[::2] and line[1] in text, (name, said)
        assert report["exit"] == (1 if level == "problem" else 0), (name, report["exit"])
        assert not {"Proxmox", "configure", "dev@", "VM"} & set(f"{text} {command}".split()), (name, said)
    assert found.held(_answer(marker.render("pi", DAY, MINE)), "") is None
    shapeless = ({"state": "present"}, {"state": "unreadable", "reason": "x"}, None)
    assert [found.held(each, MINE) for each in shapeless] == [None] * 3


def test_a_machine_s_keys_lines_name_its_configure_as_a_vm_s_do() -> None:
    """Review 497, L2: a listed machine's configure is a VM's (card J7), so a key vm_ssh_public_keys lists that its
    account lacks, and a key line no list names, each name its configure, as a VM's lines do."""
    settings = {**AW_SETTINGS, "lines": {"configure": f"aw deploy {model.LINE_NAME} --only configure"}}
    unlisted = [{"file": ".ssh/authorized_keys2", "fingerprint": "SHA256:abc"}]
    ssh = {"reached": True, "keys": {"missing": ["SHA256:abc"], "unlisted": unlisted}}
    fleet = {"settings": settings, "vms": [_row(port=2222)]}
    report = model.status_report({"localhost": {"fleet": fleet}, "pi": {"ssh": ssh}}, commands=model.LINE_LIMIT)
    missing, named = [item for item in report["attention"] if item["vm"] == "pi"]
    assert "a key of vm_ssh_public_keys is not on its account (SHA256:abc): its configure puts them" in missing["text"]
    assert missing["command"] == "aw deploy pi --only configure", missing
    assert "--only configure --remove-key <fingerprint>" in named["text"], named


def test_a_machine_whose_python_is_older_than_the_helper_s_floor_is_said_so_and_advised_no_run(monkeypatch) -> None:
    """X23 case 10 (card J8a): status's own probe refuses a Python older than the helper's floor, as the helper's
    script does, so status says the floor's line where it advised a deploy the floor then refuses; through sudo too,
    as status reads a machine (review 511's F4), and a VM's line names its template (F8). This Python is the child,
    told it is 3.9.2 before the probe's bootstrap runs."""
    told = f"import sys; sys.version_info = (3, 9, 2, 'final', 0); {reach.BOOTSTRAP}"
    argv = [sys.executable, "-I", "-B", "-c", told]
    monkeypatch.setattr(reach, "command", lambda *_, **__: argv)
    floor = {"unreachable": True, "refusal": "floor", "msg": "its Python is 3.9.2, older than the helper's floor"}
    floor["msg"] += ", Python 3.10"
    for become in (False, True):
        read = reach.read({"become": become}, {}, lambda _: None, lambda: None)
        assert read == floor, read
    ssh = found.ssh_found(read, {}, "pi", "", ["system"], False)
    report = {"localhost": {"fleet": {"settings": AW_SETTINGS, "vms": [_row(port=2222)]}}, "pi": {"ssh": ssh}}
    [said] = model.status_report(report, commands=model.LINE_LIMIT)["attention"]
    assert said["level"] == "unread" and said["text"] == (
        "not read: its Python is 3.9.2, older than the helper's floor, Python 3.10, which every run of aw's on it"
        " needs, so none reads or configures it"
    ), said
    assert said["command"] == "install a system on pi whose python3 is 3.10 or later", said
    _, way = model._ssh_refusal({"name": "alpha"}, ssh, {})
    assert way == "make alpha again from a template whose system's python3 is 3.10 or later", way


def test_a_refusal_s_kind_is_status_s_own_never_the_machine_s_document(monkeypatch) -> None:
    """Review 511's F9: a probe's final document that names a refusal of its own is read without it, and a read's kind
    is taken only where it is the floor, which reach alone gives. One child: this Python, printing the document."""
    sent = {"unreachable": True, "refusal": "changed", "msg": "REMOTE HOST IDENTIFICATION HAS CHANGED"}
    prints = f"import json, sys; sys.stdin.read(); print(json.dumps({{'started': True}})); print(json.dumps({sent!r}))"
    monkeypatch.setattr(reach, "command", lambda *_, **__: [sys.executable, "-I", "-c", prints])
    read = reach.read({"become": False}, {}, lambda _: None, lambda: None)
    assert read == {key: value for key, value in sent.items() if key != "refusal"}, read
    said = "it said nothing of use"
    for kind in ("changed", "unkeyed", "hop"):
        ssh = found.ssh_found({"unreachable": True, "refusal": kind, "msg": said}, {}, "pi", "", ["system"], False)
        assert ssh["refusal"] == model.status_refusal(said), ssh


def test_a_machine_s_changed_key_and_remote_control_lines_are_its_own(monkeypatch) -> None:
    """A host key that differs names no rename, configure or VM; Remote Control down names its port and account."""
    settings = AW_SETTINGS
    claude = {"installed": True, "api_key": True, "remote_control_wanted": True, "service": FAILED}
    found = {
        "localhost": {"fleet": {"settings": settings, "vms": [_row(port=2222)]}},
        "pi": {"ssh": {"unreachable": "REMOTE HOST IDENTIFICATION HAS CHANGED", "refusal": "changed"}},
    }
    [changed] = [item for item in model.status_report(found, commands=model.LINE_LIMIT)["attention"]]
    assert "pi's system was installed again or its host keys made anew" in changed["text"], changed
    # Review 498's L1: deploy at a terminal is the one road, which replaces the key in the fleet's vault too.
    way = "run aw deploy pi at a terminal, which shows both keys and, on your y, puts the new one in place of the old"
    assert changed["command"] == f"find out which first. If pi's host keys are new: {way} here and in the fleet's vault"
    # Review 511's F10: one text of the way, the deploy's and status's.
    monkeypatch.setattr(lines, "REKEY_WAY", "run {deploy} THE ONE WAY")
    [changed] = [item for item in model.status_report(found, commands=model.LINE_LIMIT)["attention"]]
    assert changed["command"].endswith("If pi's host keys are new: run aw deploy pi THE ONE WAY"), changed
    assert configure.rekey_way("pi").endswith("deploy pi THE ONE WAY"), configure.rekey_way("pi")
    found["pi"] = {"ssh": {"reached": True, "claude": claude}}
    [down] = [item for item in model.status_report(found, commands=model.LINE_LIMIT)["attention"]]
    assert down["command"].startswith(f"{SHELL} me@192.0.2.60 journalctl -u claude-remote-control -n 50"), down


# ------------------------------------------------------------------------- X23's case 7 and its lows (J12a) ----


def _machine(name: str, address: str, port: int = 22, alias: bool | None = None) -> dict:
    """name's row as Listed gives it, reached as me at address and port, with its alias as status_inputs found it."""
    one = {"name": name, "identity": runner.listed_identity(name), "address": address, "repos": None}
    return status_pool.Listed._row({**one, "user": "me", "port": port, "alias": alias})


def _read(
    *rows: dict, ssh: dict, aliases: bool = True, fleet: dict | None = None, sections: tuple[str, ...] = model.SECTIONS
) -> dict:
    """The report of rows, each read as ssh says, in a fleet whose aliases are on or off, drawn by sections."""
    settings = {**AW_SETTINGS, "sections": list(sections)}
    whole = {**(fleet or {}), "settings": settings, "vms": [*(fleet or {}).get("vms", []), *rows]}
    whole["aliases"] = [] if aliases else None
    found = {"localhost": {"fleet": whole}, **{row["name"]: {"ssh": ssh} for row in rows}}
    return model.status_report(found, commands=model.LINE_LIMIT)


def test_a_machine_s_ssh_lines_name_its_alias_and_one_with_none_is_said_with_the_line_that_writes_it() -> None:
    """X23 case 7: where the managed SSH config holds a listed machine's alias of this fleet's, the lines that say ssh
    to it name the alias, which carries its identity, its key file and its route; one with none is said, with its own
    aliases' line, which opens no host (review 526), and its lines name its account and address; with the aliases off,
    none is said. X23's low: no line of a machine names --tags, as status reads no adoption marker."""
    claude = {"installed": False, "remote_control_wanted": True, "service": FAILED}
    reached = {"reached": True, "system": {"security": 2}, "claude": claude}
    pi, nas = _machine("pi", "pi.example.test", 2222, True), _machine("nas", "198.51.100.110", alias=False)
    report = _read(pi, nas, ssh=reached)
    said = {(item["vm"], item["text"]): item["command"] for item in report["attention"]}
    commands = [item["command"] for item in report["attention"]]
    assert said[("pi", "2 security upgrades wait to be installed")] == "ssh -t pi sudo apt-get upgrade", said
    assert said[("nas", "2 security upgrades wait to be installed")] == "ssh -t me@198.51.100.110 sudo apt-get upgrade"
    assert said[("nas", "it has no SSH alias")] == "aw deploy nas --only ssh-config", said
    assert ("pi", "it has no SSH alias") not in said, said
    assert said[("pi", "Claude Code is not installed")] == "aw deploy pi --only configure", said
    claude["installed"] = True
    claude["api_key"] = True
    report = _read(pi, ssh=reached)
    [down] = [item for item in report["attention"] if item["text"].startswith("Remote Control")]
    then = "aw deploy pi --only configure starts it again"
    assert down["command"] == f"ssh pi journalctl -u claude-remote-control -n 50, then {then}", down
    commands += [item["command"] for item in report["attention"]]
    assert not [command for command in commands if "--tags" in command], commands
    report = _read(_machine("nas", "198.51.100.110"), ssh=reached, aliases=False)
    assert not [item for item in report["attention"] if "alias" in item["text"]], report["attention"]


def test_a_machine_s_access_row_names_its_alias_and_holds_its_address_and_a_fleet_with_no_host_has_no_storage() -> None:
    """X23's lows: an address of 14 or 15 characters ran into the next column, and a fleet with no Proxmox host said
    a template; the ACCESS row of a machine names its alias where it has one (aw code, the hint below, goes there). A
    longer host name is cut, so the tailnet column stays within the report's width (review 526)."""
    far = "a-long-host-name-of-a-machine.example.test"
    rows = [_machine("pi", "pi.example.test", alias=True), _machine("nas", "198.51.100.110", alias=False)]
    rows.append(_machine("far", far, alias=True))
    hostless = model.status_fleet([], aliases=[], settings={}, hostless=True)
    tailnet = {"case": "unmanaged", "backend": "Running", "dns_name": "far-machine.tail0000.ts.net"}
    tailnet["ipv4"] = "100.64.0.1"
    report = _read(*rows, ssh={"reached": True, "tailscale": tailnet}, fleet=hostless)
    assert report["template"] == {}, report["template"]
    text = view.status_text(report, lines=status_inputs.lines(""))
    assert "STORAGE" not in text and "template" not in text, text
    access = text[text.index("ACCESS") :].splitlines()
    assert [line for line in access if re.match(r" pi +pi\.example\.test {2,}pi ", line)], access
    assert [line for line in access if re.match(r" nas +198\.51\.100\.110 {2,}none", line)], access
    [row] = [line for line in access if line.startswith(" far ") and f" {far[:14]}" in line]
    assert f" {far[:14]}…  far " in row and row.endswith("  100.64.0.1  unmanaged") and len(row) <= view.WIDTH, row
    with_host = _read(*rows, ssh={"reached": True}, fleet=model.status_fleet([], settings={}))
    assert "template" in view.status_text(with_host, lines=status_inputs.lines(""))


def test_status_reads_a_machine_s_alias_as_the_aliases_write_and_own_it() -> None:
    """status_listed_aliases holds to engine/aliases.py's own: its fleet line's pattern, its origin, and ours of a file
    that holds this fleet's machine, another fleet's, one with no fleet line and a host's VM of a machine's name."""
    from claude_vm.engine import aliases

    assert (model.FLEET_LINE.pattern, model.LISTED_ORIGIN) == (aliases.FLEET.pattern, aliases.LISTED)
    ours, other = FLEET_ID, "0" * 8 + FLEET_ID[8:]
    text = "".join(
        (
            _block("pi", aliases.LISTED, ours),
            _block("nas", aliases.LISTED, other),
            _block("box", aliases.LISTED),
            _block("ts", "pve", ours),
        )
    )
    kept = [one["name"] for one in aliases.kept_blocks(text) if (one["origin"], one["fleet"]) == (aliases.LISTED, ours)]
    assert model.status_listed_aliases(text, ours) == kept == ["pi"] and model.status_listed_aliases(text, "") == []


def test_the_vms_section_alone_reads_a_machine_s_system_but_never_apt_s_upgrades() -> None:
    """X23's low: --only vms showed every machine unknown. vms reads a listed machine, whose row is its probe's: its
    system, but apt's simulation, which only the system and work sections ask, and no VM is dialled for it. Its system
    items are said only where the run asks that part, and sign-ins alone read none of it (review 526)."""
    asked = {"user": "me", "limit": 25, "system": {"upgrades": True}, "claude": {"unit": "u"}}
    run = SimpleNamespace(sections=["vms"], known={})
    sections = engine.Run.machine_sections(run)
    read = engine.Run.asked(run, {"asked": asked}, "pi/machine", sections)
    assert read["system"]["upgrades"] is False and "claude" not in read and asked["system"]["upgrades"], read
    assert model.status_listed_read(["vms"]) and not model.status_needs_ssh(["vms"])
    assert not model.status_listed_read(["storage", "capacity"])
    run.sections = ["vms", "system"]
    assert engine.Run.asked(run, {"asked": asked}, "pi/machine", engine.Run.machine_sections(run))["system"]["upgrades"]
    run.sections = ["sign-ins"]
    assert engine.Run.machine_sections(run) == ["sign-ins"]
    reboot = {"reached": True, "system": {"reboot_required": True, "uptime": 60}, "unread": {"system": "it failed"}}
    for sections, said in ((("vms",), False), (("vms", "system"), True)):
        report = _read(_machine("pi", "pi.example.test", alias=True), ssh=reboot, sections=sections)
        texts = [item["text"] for item in report["attention"]]
        assert any(text.startswith("waits for a reboot") for text in texts) is said, (sections, texts)
        assert ("its system was not read: it failed" in texts) is said, (sections, texts)
        assert report["vms"][0]["uptime"] == 60, report["vms"]


def test_a_machine_s_role_lines_name_its_whole_configure_and_its_gh_line_its_alias() -> None:
    """X23's low: a VM's role lines name --tags, a machine's its whole configure. Its gh line names its alias where it
    has one, else its account at its address."""
    assert not [line for line in status_inputs._commands("pi", "", listed=True).values() if "--tags" in line]
    assert "--tags github_projects" in status_inputs._commands("alpha", "")["github_configure"]
    scopes = {"active": True, "state": "success", "login": "octocat", "scopes": "repo"}
    stdout = json.dumps({"hosts": {"github.com": [scopes]}})
    part = {"found": True, "kind": "oauth", "status": {"rc": 0, "stdout": stdout}}
    settings = {
        "user": "me",
        "auth": True,
        "auth_method": "auto",
        "token_wanted": False,
        "token_set": False,
        "configure_command": "aw deploy pi --only configure",
        "login_command": "aw login pi --only github",
        "workflow_asked": True,
    }
    said = found.github_found(part, {**settings, "alias": "pi"}, "198.51.100.110")["line"]
    assert said.endswith("add it with: ssh -t pi gh auth refresh -h github.com -s workflow"), said
    said = found.github_found(part, settings, "198.51.100.110")["line"]
    assert said.endswith("add it with: ssh -t me@198.51.100.110 gh auth refresh -h github.com -s workflow"), said
