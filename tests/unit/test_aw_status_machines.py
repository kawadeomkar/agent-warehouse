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
import json
import os
import shutil
import struct
import sys
import time
from pathlib import Path

import pytest
from aw_kit import run_aw
from aw_machine import _made_up_key, machine, ssh_stand_in
from fleet_fixture import HOST, Template
from harness import REPO, _pve, _pve_requests
from pki import proxmox_pki
from test_aw_status_hosts import OTHER, _current, two  # noqa: F401
from test_aw_status_pool import API_ONLY, LISTED, _aw, _report, _tree, made  # noqa: F401
from test_status import PROMISED_KEYS

from claude_vm.cli import status, status_inputs, status_pool
from claude_vm.engine import configure
from claude_vm.fleet import hosts, paths, sealed, vaultkey
from claude_vm.guest import keys as guest_keys
from claude_vm.runs import children
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.status import found, lines, model, reach
from claude_vm.status import hosts as status_hosts
from claude_vm.tui import status as view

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
    machine with every key the report promises a VM and its Proxmox ones null, and every VM's of kind vm."""
    # beta and gamma made two days ago, as alpha was (harness.fake_fleet): a VM made just now has a point of its day
    # more for each minute it lives, and the two reports are read moments apart, often a minute apart.
    for vmid in (9011, 9012):
        _pve(made.base, "PUT", "fake/disk-ctime", vmid=vmid, ctime=int(time.time()) - 2 * 86400)
    alone = _report(_aw(made, home, tmp_path, "--json", "--only", API_ONLY))
    pi = machine(tmp_path / "machines", "pi")
    _listed(pi)
    ran = _aw(made, home, tmp_path, "--json", "--only", API_ONLY)
    new = _report(ran)
    assert set(PROMISED_KEYS["report"]) <= set(new), sorted(set(PROMISED_KEYS["report"]) - set(new))
    *vms, listed = new["vms"]
    assert [vm["name"] for vm in vms] == LISTED and {vm["kind"] for vm in vms} == {"vm"}, new["vms"]
    assert listed["kind"] == "machine" and listed["name"] == "pi" and set(listed) == set(vms[0]) | OWN_KEYS, listed
    assert set(PROMISED_KEYS["vm"]) <= set(listed), sorted(set(PROMISED_KEYS["vm"]) - set(listed))
    assert [key for key in PROXMOX_KEYS if listed[key] is not None] == [], listed
    assert (listed["mem_source"], listed["key_alias"]) == ("guest", "agent-warehouse-machine-pi"), listed
    assert listed["address"] == pi.address, listed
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
    not read, and the line says only the two default files were."""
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
    after = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in (pi.home / ".ssh").iterdir()}
    assert after == before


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
