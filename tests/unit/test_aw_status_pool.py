"""aw status's reader of the fleet, the pool's members and their records (lib/claude_vm/cli/status_pool.py;
docs/architecture/engine/3-cli.md §16.3), against the fake Proxmox on E4's fleet folder.

The pool's members, by their records, are the fleet's VMs, with every key the report has kept since 1.x and the run's
own time beside them; aw status sends GETs alone; a member with no record, or a copy's, is no VM of the report and is
said in a line; a job a record names that this computer has none of is said as another computer's, and a lost one of
its own as lost; a VM with no host key filed here is never dialled; a VM's unapplied change is "not known"; under
proxmox_audit_scope: node each VM outside the pool is read for its disks alone, and only where the storage or capacity
section is asked for, so that nothing else of it reaches the report, the JSON or the log; under pool the node's other
VMs are not read at all and a line says so; every line names aw and parses back through the one check; a node's grant
lines name what aw init makes and, run as root, let the token read its figures; and nothing of the fleet's folder is
written. What aw status imports is held by tests/unit/test_aw_cli_imports.py.
"""

from __future__ import annotations

import ast
import functools
import hashlib
import json
import os
import re
import shlex
import threading
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import run_launcher
from aw_machine import _made_up_key, filed, machine, planted, ssh_stand_in
from fleet_fixture import HOST, Template, recorded, refusing_ssh, whole_fleet
from harness import (
    ENGINE_POOL,
    REPO,
    _json_lines,
    _pve,
    _pve_requests,
    _pve_vm,
    fake_fleet,
)
from pki import proxmox_pki
from test_aw_cli_imports import _checkout
from test_aw_hostkeys import IDENTITY
from test_aw_hostkeys import OTHER as UNKEPT
from test_status import ED25519, PROMISED_KEYS
from test_status_vms import CASES

from claude_vm import proxmox, trust
from claude_vm.cli import parse, status_inputs, status_pool
from claude_vm.engine import access
from claude_vm.fleet import hosts, mark, overrides, paths
from claude_vm.fleet import record as fleet_record
from claude_vm.guest import keys as guest_keys
from claude_vm.pve import client, privileges
from claude_vm.pve import record as block
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS, VERBS
from claude_vm.status import engine, found, model, reach
from claude_vm.vendors.transport import TimedOut, TransportError

# The fleet's VMs (harness.fake_fleet's): alpha and beta running, gamma stopped.
FLEET_VMS = {9010: "alpha", 9011: "beta", 9012: "gamma"}
# whole_fleet's VM on a node that is down, nameless, tagged as the fleet's, and a member of the pool too. Today's
# report makes it a row of the fleet by its tag; aw's never judges it, since its configuration cannot be read, so it is
# one "unread" line of its own and one of the node's other VMs, never a row: the comparison holds it apart so.
DOWN = (8001,)
LISTED = list(FLEET_VMS.values())
# A read of a running VM's system or file systems through its guest agent, as the fake's decided.log names its path.
AGENT_READ = re.compile(r"/nodes/pve/qemu/(\d+)/agent/(get-osinfo|get-fsinfo)\Z")
# The folder _aw's checkout is made under: long, as macOS's temporary folders are (lines.py names the program by it).
LONG = "a-checkout-at-a-long-path-" * 4
# The sections read through the API alone: no VM is dialled, so the two reports are the API's reads alone.
API_ONLY = "vms,storage,capacity"
# A fleet's ID, the one the pool's mark is held to, and another's.
FLEET, ANOTHER = (f"{each * 8}-{each * 4}-4{each * 3}-8{each * 3}-{each * 12}" for each in "12")
# aw's line on the fake's template, judged by pve/template.py's judge (card E11), which refuses it, being no member of
# the pool with no record of this engine's build.
AW_ALONE = ("template", "is no member of the pool")
# A VM outside the pool, under scope node, and what of its configuration would be found where more of it were kept
# than its disks' sizes.
OUTSIDE = (9013, "outsider")
OUTSIDE_MARK = "outside-notes-never-shown"
# The command's words, one verb of the table each, that a line's text may name after the program.
_VERB = "(?:" + "|".join(sorted(map(re.escape, VERBS))) + r")\b"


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


def _made(home, tmp_path, pki, engine_guard, template, enforce=False):
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=enforce):
        fleet = whole_fleet(home, base, directory, pki, template=template)
        recorded(base, FLEET_VMS, down=DOWN)
        engine_guard.first_on_path(refusing_ssh(home))
        yield fleet


@pytest.fixture
def made(home, tmp_path, pki, engine_guard, worker_fleet):
    """E4's whole fleet against the fake, its VMs tagged and its pool's members with their records; a refusing ssh
    first on PATH from then on."""
    yield from _made(home, tmp_path, pki, engine_guard, worker_fleet)


@pytest.fixture
def held(home, tmp_path, pki, engine_guard, worker_fleet):
    """made, with the fake holding the engine's token to the table of privileges (harness.fake_fleet's enforce): the
    test fails at its end where a request of the token's was a call no row of the table names."""
    yield from _made(home, tmp_path, pki, engine_guard, worker_fleet, enforce=True)


def _aw(made, home, tmp_path, *words, env=None, first=None):
    # A checkout of the test's own, made once a test, whose lib/ is this checkout's, which names status's handler. At a
    # long path, as macOS's temporary folders are: a line names the program by its path, so every command is longer
    # than a field's limit (status/model.py's FIELD_LIMIT), and must still be whole.
    where = tmp_path / LONG / "made"
    checkout = where / "checkout" if where.exists() else _checkout(where, {})
    on_path = (first,) if first is not None else (refusing_ssh(home),)
    return run_launcher(
        "status", *words, home=home, launcher=checkout / "aw", first_on_path=on_path, env=env, timeout=180
    )


def _report(ran) -> dict:
    assert ran.returncode in (0, 1, 2), ran.stderr[-2000:]
    assert "Traceback" not in ran.stderr, ran.stderr[-2000:]
    return json.loads(ran.stdout)


def _lines(report: dict) -> list[str]:
    """Every command the report names: each item's, and every *_command of the document."""
    found: list[str] = []

    def walk(value, key=""):
        if isinstance(value, dict):
            for inner_key, inner in value.items():
                walk(inner, inner_key)
        elif isinstance(value, list):
            for inner in value:
                walk(inner, key)
        elif isinstance(value, str) and (key == "command" or key.endswith("_command")) and value:
            found.append(value)

    walk(report)
    return found


def _tree(root: Path, leave: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and leave not in path.parents
    }


# ------------------------------------------------------------------------------------------ the comparison ----


def test_the_pool_and_its_records_give_the_fleet_s_report(made, home, tmp_path) -> None:
    """The pool's members by their records are the report's VMs, in the listing's order, with every key the report has
    kept since 1.x and the run's own time; the member on a node that is down is one unread line and no VM; the fake's
    template is said as the judge refuses it; and the exit is the report's own. A value of each section is the fake's
    own, as its API gives it: Proxmox's version and nodes, the storage's size and use, each node's guests, and each VM's
    memory, cores, day of CPU, age and alias."""
    aliases = paths.user_home(os.environ).joinpath(*hosts.ALIASES)
    aliases.parent.mkdir(parents=True, exist_ok=True)
    aliases.write_text(f"# BEGIN agent-warehouse: alpha\n# origin: {HOST}\nHost alpha\n# END agent-warehouse: alpha\n")
    ran = _aw(made, home, tmp_path, "--json", "--only", API_ONLY)
    report = _report(ran)
    assert [vm["name"] for vm in report["vms"]] == LISTED, report["vms"]
    _holds_the_fake_s_values(made.base, report)
    assert set(PROMISED_KEYS["report"]) <= set(report) and report[status_pool.KNOWN_AT] == report["now"]
    for vm in report["vms"]:
        assert set(PROMISED_KEYS["vm"]) <= set(vm), sorted(set(PROMISED_KEYS["vm"]) - set(vm))
    for vmid in DOWN:
        [said] = [item for item in report["attention"] if item["vm"] == f"VMID {vmid}"]
        assert said["level"] == "unread" and "on a node that is down" in said["text"], said
    subject, words = AW_ALONE
    assert len([item for item in report["attention"] if item["vm"] == subject and words in item["text"]]) == 1
    assert ran.returncode == report["exit"], ran.stderr[-2000:]


def _holds_the_fake_s_values(base: str, report: dict) -> None:
    """Each section of report holds the fake's own values, read from its API at base (review 425's M4)."""
    nodes = _pve(base, "GET", "nodes")["data"]
    assert report["proxmox"]["version"] == _pve(base, "GET", "version")["data"]["version"]
    assert report["proxmox"]["nodes"] == sorted(node["node"] for node in nodes)
    [disk] = [
        one for one in _pve(base, "GET", "cluster/resources", type="storage")["data"] if one["storage"] == "local-lvm"
    ]
    [storage] = report["storages"]
    assert (storage["storage"], storage["total"], storage["used"]) == ("local-lvm", disk["maxdisk"], disk["disk"])
    # Each node's guests, running and not, the template aside; the token reads no node's figures (no Sys.Audit).
    guests = [one for one in _pve(base, "GET", "cluster/resources", type="vm")["data"] if not one.get("template")]
    for node in report["capacity"]:
        for state in ("running", "stopped"):
            on = [
                one
                for one in guests
                if one["node"] == node["node"] and (one["status"] == "running") == (state == "running")
            ]
            held = (sum(one["maxcpu"] for one in on), sum(one["maxmem"] for one in on))
            assert (node[state]["vcpus"], node[state]["memory"]) == held, (node["node"], state, node[state])
        assert node["read"] is False and node["threads"] is None, node
    # alpha was made two days ago, its day of CPU the fake's whole: by two hours, 0.05 more 0.04 for each two hours of
    # its age, over five; beta and gamma were made now, and have no history before.
    for vm in report["vms"]:
        config = _pve(base, "GET", f"nodes/{vm['node']}/qemu/{vm['vmid']}/config")["data"]
        assert (vm["maxmem"], vm["vcpus"]) == (int(config["memory"]) * 1024**2, int(config["cores"])), vm["name"]
        assert vm["alias"] is (vm["name"] == "alpha"), vm["name"]
        assert vm["created_ago"] == ("2 d ago" if vm["name"] == "alpha" else "just now"), vm["name"]
    alpha = report["vms"][LISTED.index("alpha")]["api"]["cpu_24h"]
    wanted = [0.05 + 0.04 * ((11 - bucket) % 5) for bucket in range(12)]
    assert all(abs(one - want) < 0.005 for one, want in zip(alpha, wanted, strict=True)), alpha
    assert report["vms"][LISTED.index("beta")]["api"]["cpu_24h"][:11] == [None] * 11


def _agent_reads_decided(directory: Path) -> set[tuple[int, str]]:
    """Each VM and agent read, get-osinfo or get-fsinfo, that the fake in directory/pve decided a request of the
    engine's token by, by its row held on the VM's path: its decided.log, which it writes under enforcement alone, and
    for a token made through the API alone (test_aw_pve_writes.py's _decided)."""
    log = directory / "pve" / "decided.log"
    decided = set()
    for entry in _json_lines(log):
        read = AGENT_READ.match(entry["path"])
        if read:
            assert (entry["by"], privileges.CALLS[entry["row"]].route.rsplit("/", 1)[-1]) == ("path", read[2]), entry
            decided.add((int(read[1]), read[2]))
    return decided


def test_the_running_vms_system_and_root_disk_are_shown_and_every_read_is_one_the_table_of_privileges_names(
    held, home, tmp_path
) -> None:
    """aw status --json --only vms, as the agents' server's cap check runs it, reads each running VM's system and file
    systems through its guest agent (get-osinfo, get-fsinfo) with the engine's token: alpha and beta, running, are
    shown with their system and their root disk's use; the fake decided each read of each by its row on the VM, which
    it does under enforcement alone (review 204's fault F1: the rows out and enforcement off passed without it); and
    its own check at the fleet's end finds no request the table does not cover (experiment X63 found 216 such reads;
    card B37)."""
    _pve(held.base, "PUT", "fake/agent-ready-after", polls=0)
    report = _report(_aw(held, home, tmp_path, "--json", "--only", "vms"))
    running = {vm["name"]: vm for vm in report["vms"] if vm["status"] == "running"}
    assert sorted(running) == ["alpha", "beta"]
    for name, vm in running.items():
        assert vm["os"]["pretty"] == "Ubuntu 24.04.3 LTS", (name, vm["os"])
        assert vm["root"]["total"] == 31 * 1024**3 and vm["root"]["used"] == 11 * 1024**3, (name, vm["root"])
    assert _agent_reads_decided(tmp_path / "fake") == {
        (vmid, read) for vmid, name in FLEET_VMS.items() if name in running for read in ("get-osinfo", "get-fsinfo")
    }


def test_a_member_on_a_node_that_is_down_is_one_unread_line_and_never_a_vm_of_the_report(made, home, tmp_path) -> None:
    # 8000 and 8001 on pve2, which is down: neither is read, so neither is known to be this fleet's; 8000 has no tag
    # and no record, which no reader could tell, its node being down.
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="8000")
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "vms"))
    assert [vm["name"] for vm in report["vms"]] == LISTED
    assert not [vm for vm in report["vms"] if vm.get("vmid") in (8000, *DOWN)]
    for vmid in (8000, *DOWN):
        said = [item for item in report["attention"] if item["vm"] == f"VMID {vmid}"]
        assert len(said) == 1 and said[0]["level"] == "unread", report["attention"]
        assert "on a node that is down" in said[0]["text"] and "not known to be this fleet's" in said[0]["text"]


def test_every_request_is_a_get_and_nothing_of_the_fleet_s_folder_is_written(made, home, tmp_path) -> None:
    where = paths.home(REPO)
    before_tree = _tree(where.root, paths.status_cache(where))
    before = len(_pve_requests(tmp_path / "fake"))
    report = _report(_aw(made, home, tmp_path, "--json"))
    sent = _pve_requests(tmp_path / "fake")[before:]
    assert sent and {request["method"] for request in sent} == {"GET"}
    assert _tree(where.root, paths.status_cache(where)) == before_tree
    # Each VM's unapplied change is not known while its record keeps no digest it converged to.
    assert [vm["unapplied"] for vm in report["vms"]] == [status_pool.NOT_KNOWN] * len(LISTED)


def test_an_unapplied_change_is_said_where_the_record_s_digest_is_not_the_one_the_settings_make_now() -> None:
    pool = status_pool.Pool.__new__(status_pool.Pool)
    pool.said, pool.host_flag, pool.desired = [], "", lambda name: "a" * 64
    assert pool._unapplied("delta", "a" * 64) == "no" and pool._unapplied("delta", "") == status_pool.NOT_KNOWN
    assert pool.said == []
    assert pool._unapplied("delta", "b" * 64) == "yes"
    [item] = pool.said
    assert (item["level"], item["vm"]) == ("todo", "delta") and "since delta last converged" in item["text"]
    assert shlex.split(item["command"]) == ["aw", "deploy", "delta", "--only", "configure"]

    def refused(name: str) -> str:
        raise ValueError("the settings hold no value of vm_user")

    def gone(name: str) -> str:
        raise FileNotFoundError("roles/common/tasks/tmux.yml")

    for pool.desired in (None, refused, gone):
        assert pool._unapplied("delta", "b" * 64) == status_pool.NOT_KNOWN and len(pool.said) == 1


def test_every_line_names_aw_and_parses_back_through_the_one_check(made, home, tmp_path) -> None:
    # Each line the model and the drawing name, printed whole for one host and for a host of several, read back by the
    # one check as the words it was printed from (the code form's placeholders aside, which name no value; the key
    # form's given a fingerprint).
    for host in ("", "nuc"):
        for key, line in status_inputs.lines(host).items():
            words = shlex.split(line)
            assert words[0] == "aw" and (not host or "--host" in words or words[1] == "help"), line
            if key == "remove_key":
                words = ["SHA256:" + "A" * 43 if word == "<fingerprint>" else word for word in words]
            if key != "code_form":
                assert parse.read(words[1:]).verb == words[1], line
    # A report of a fleet with every kind of line this reader adds: none names just, and each command that names the
    # program names aw (the printer's line, made whole by the printer: tests/unit/test_aw_cli_printer.py).
    _pve_vm(made.base, 9013, "delta", tags="agent-warehouse")
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9013")
    recorded(made.base, (9012,), job="0123456789abcdef")
    ran = _aw(made, home, tmp_path, "--json")
    report = _report(ran)
    assert not re.search(rf"\bjust {_VERB}", ran.stdout), ran.stdout[-2000:]
    named = [command for command in _lines(report) if re.search(rf"\baw {_VERB}", command)]
    assert any("aw destroy delta" in command for command in named), named
    assert any("aw logs 0123456789abcdef" in command for command in named), named


# ------------------------------------------------------------------------------------------ the members ----


def test_a_member_with_no_record_is_not_the_fleet_s_and_is_said_with_the_line_that_deletes_it(
    made, home, tmp_path
) -> None:
    # Tagged as today's were, a member of the pool, and no record: never a VM of the report.
    _pve_vm(made.base, 9013, "delta", tags="agent-warehouse")
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9013")
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "vms"))
    assert [vm["name"] for vm in report["vms"]] == LISTED
    [item] = [item for item in report["attention"] if item["vm"] == "delta"]
    assert item["level"] == "todo"
    assert item["text"].startswith(f"it is a member of pool {ENGINE_POOL} with no record of this engine's")
    assert "aw destroy delta --confirm delta --set destroy_allow_unrecorded=true" in item["command"]


def test_a_copy_s_record_is_said_in_the_rule_s_own_words_and_a_vm_outside_the_pool_is_no_vm_of_it(
    made, home, tmp_path
) -> None:
    # alpha's record given to a clone of it, which the pool holds: a copy; and epsilon, tagged, outside the pool.
    alpha = _pve(made.base, "GET", "nodes/pve/qemu/9010/config")["data"]
    _pve_vm(made.base, 9013, "delta", tags="agent-warehouse", description=alpha["description"])
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9013")
    _pve_vm(made.base, 9014, "epsilon", tags="agent-warehouse")
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "vms"))
    assert [vm["name"] for vm in report["vms"]] == LISTED
    [item] = [item for item in report["attention"] if item["vm"] == "delta"]
    assert item["level"] == "problem" and "copy" in item["text"] and "never changed or deleted" in item["text"]
    assert report["exit"] == 2 or report["counts"]["problem"] >= 1
    assert not [item for item in report["attention"] if item["vm"] == "epsilon"]


def test_a_golden_s_build_vm_is_never_named(made, home, tmp_path) -> None:
    name = "agent-warehouse-build-dddddddddddd"
    _pve_vm(made.base, 9013, name)
    uuid = _pve(made.base, "GET", "nodes/pve/qemu/9013/config")["data"]["smbios1"].removeprefix("uuid=").split(",")[0]
    build = {"kind": "build", "uuid": uuid, "job": "2026112812000001", "key": "d" * 64, "built": "2026-11-28T12:00:00Z"}
    _pve(made.base, "PUT", "nodes/pve/qemu/9013/config", description=block.render("", build))
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9013")
    ran = _aw(made, home, tmp_path, "--json", "--only", "vms")
    assert [vm["name"] for vm in _report(ran)["vms"]] == LISTED and name not in ran.stdout, ran.stdout


def test_two_members_that_carry_one_uuid_are_each_refused_as_twins(made, home, tmp_path) -> None:
    # delta given alpha's SMBIOS UUID and its record, as a restore without unique leaves them: neither is the fleet's
    # to change, since nothing tells them apart.
    alpha = _pve(made.base, "GET", "nodes/pve/qemu/9010/config")["data"]
    _pve_vm(made.base, 9013, "delta", description=alpha["description"], smbios1=alpha["smbios1"])
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9013")
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "vms"))
    assert [vm["name"] for vm in report["vms"]] == [name for name in LISTED if name != "alpha"]
    for name, other in (("alpha", 9013), ("delta", 9010)):
        said = [item for item in report["attention"] if item["vm"] == name and "carries one UUID" in item["text"]]
        assert said and said[0]["level"] == "problem" and f"with VMID {other}" in said[0]["text"], report["attention"]


def test_a_record_s_job_that_is_no_job_line_is_its_record_unread_and_never_ends_the_run(made, home, tmp_path) -> None:
    # Anyone who may set gamma's notes may write its record's job: one that is no job line (pve/record.py's JOB, card
    # G22) is a record neither reader reads, said as the engine says it, and the VM is never changed.
    recorded(made.base, (9012,))
    notes = _pve(made.base, "GET", "nodes/pve/qemu/9012/config")["data"]["description"]
    planted = notes.replace(block.END, f"job: not-a-job\n{block.END}")
    _pve(made.base, "PUT", "nodes/pve/qemu/9012/config", description=planted)
    ran = _aw(made, home, tmp_path, "--json", "--only", "vms")
    report = _report(ran)
    # Never 3, a failed run: 0, 1 or 2 by the fleet's own lines.
    assert ran.returncode == report["exit"] and ran.returncode in (0, 1, 2)
    [item] = [item for item in report["attention"] if item["vm"] == "gamma"]
    assert item["level"] == "problem" and "job is a job's ID" in item["text"] and not item["command"]
    assert [vm["name"] for vm in report["vms"]] == [name for name in LISTED if name != "gamma"]


def test_a_template_that_carries_a_vm_s_uuid_makes_it_a_twin_as_the_engine_does(made, home, tmp_path) -> None:
    # delta, given alpha's SMBIOS UUID and its record and made a template, a member of the pool, as a restore without
    # unique and a convert leave it: the engine's reader refuses alpha as a twin (engine/fleet.py's _members), and so
    # does status's, by the one function both call.
    alpha = _pve(made.base, "GET", "nodes/pve/qemu/9010/config")["data"]
    _pve_vm(made.base, 9013, "delta", description=alpha["description"], smbios1=alpha["smbios1"])
    _pve(made.base, "POST", "nodes/pve/qemu/9013/template")
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9013")
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "vms"))
    assert [vm["name"] for vm in report["vms"]] == [name for name in LISTED if name != "alpha"]
    said = [item for item in report["attention"] if item["vm"] == "alpha" and "carries one UUID" in item["text"]]
    assert said and said[0]["level"] == "problem" and "with VMID 9013" in said[0]["text"], report["attention"]
    assert not [item for item in report["attention"] if item["vm"] == "delta"]
    for module in ("lib/claude_vm/cli/status_pool.py", "lib/claude_vm/engine/fleet.py"):
        assert "ownership.twins(" in (REPO / module).read_text(), module


def test_the_template_said_is_the_guest_at_proxmox_template_vmid_in_the_judge_s_words_alone(made, home, tmp_path):
    """Review 433's M2: with proxmox_template_vmid 9100, the fake's template of the base's name at 9000 is no template
    of the report's; status says the guest at the ID as aw deploy judges it, missing, then a VM and a container
    refused, never in 2.x's words of a record."""
    where = paths.home(REPO)
    overrides.set(where, "proxmox_template_vmid", 9100, HOST, overrides.read(where, HOST).host.digest)
    ran = _aw(made, home, tmp_path, "--json", "--only", "storage")
    report = _report(ran)
    assert report["template"]["missing"] is True and "vmid" not in report["template"], report["template"]
    assert not [item for item in report["attention"] if item["vm"] == "template"], report["attention"]
    # A member of the pool, so that its configuration, the one read at 9100, is what judges it.
    _pve_vm(made.base, 9100, "other", description="")
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9100")
    ran = _aw(made, home, tmp_path, "--json", "--only", "storage")
    report = _report(ran)
    assert report["template"]["vmid"] == 9100, report["template"]
    [item] = [item for item in report["attention"] if item["vm"] == "template"]
    assert item["text"].startswith("ID 9100 holds a VM, not the finished template") and "9000" not in item["text"], item
    for text in (ran.stdout, ran.stderr):
        assert "no record of how" not in text and "earlier version" not in text
    # The fake's container, 9003, whose configuration is never read as a VM's: the listing alone refuses it.
    overrides.set(where, "proxmox_template_vmid", 9003, HOST, overrides.read(where, HOST).host.digest)
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "storage"))
    [item] = [item for item in report["attention"] if item["vm"] == "template"]
    assert item["text"].startswith("ID 9003 holds a container"), item


def test_a_cut_build_s_vm_at_proxmox_template_vmid_is_said_with_the_line_that_removes_it_and_builds(
    made, home, tmp_path
) -> None:
    """Card L18g: at 9100, a VM of the template's name whose notes are the build's record of a run of this computer's
    that has ended, naming its own UUID, as a build over root SSH that was cut short leaves it: status says it in the
    judge's words, with the deploy line that removes it and builds."""
    where = paths.home(REPO)
    overrides.set(where, "proxmox_template_vmid", 9100, HOST, overrides.read(where, HOST).host.digest)
    _pve_vm(made.base, 9100, "ubuntu-24.04-cloudinit", description="")
    identity = proxmox.smbios_uuid(_pve(made.base, "GET", "nodes/pve/qemu/9100/config")["data"])
    ended = jobs.create(paths.jobs_dir(where), "deploy", "deploy", HOST, [], {"kind": "terminal"}, True)
    try:
        ended.update(outcome="cancelled")
        marked = block.render("", {"kind": "build", "uuid": identity, "job": ended.id})
        _pve(made.base, "PUT", "nodes/pve/qemu/9100/config", description=marked)
        _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9100")
        report = _report(_aw(made, home, tmp_path, "--json", "--only", "storage"))
    finally:
        jobs.drop(ended)
    [item] = [item for item in report["attention"] if item["vm"] == "template"]
    assert item["text"].startswith("ID 9100 holds the VM a build of the base template"), item
    assert f"(job {ended.id}): a build over root SSH removes it first" in item["text"], item
    assert item["level"] == "todo" and item["command"].endswith("/aw deploy --only template"), item


@pytest.mark.parametrize(
    ("state", "seed", "words"),
    [
        pytest.param("running", False, None, id="its run still runs"),
        pytest.param("cancelling", False, None, id="its run is stopping"),
        pytest.param("cancelled", False, "", id="ended"),
        pytest.param("failed", True, "On the seed route it is not removed through the API: remove it", id="seed"),
        pytest.param(None, False, "It is left, since that run is no run of this computer's: remove it", id="none"),
        pytest.param(OSError("unread"), False, "since this computer's jobs could not be read (unread)", id="unread"),
    ],
)
def test_status_gives_a_cut_build_s_vm_the_line_the_run_would_take(monkeypatch, tmp_path, state, seed, words) -> None:
    """Review 593's L3: nothing while the run that left it still runs; deploy's line where that run, this computer's,
    has ended; on the seed route that route's way on; else qm destroy, as the build's refusal says."""
    from claude_vm.pve import template

    reader = status_pool.Pool({**_given(tmp_path), "seed": seed})

    def find(folder: str, job: str) -> object:
        if isinstance(state, OSError):
            raise state
        return None if state is None else object()

    monkeypatch.setattr(status_pool.jobs, "find", find)
    monkeypatch.setattr(status_pool.jobs, "state", lambda found: state)
    compared = template.Compared(template.CUT, "t", 9000, "pve", ENGINE_POOL, job="c0ffee00c0ffee00")
    said = reader._cut(compared)
    if words is None:
        assert said == []
        return
    [item] = said
    assert item["text"].startswith(compared.said()) and words in item["text"], item
    assert item["command"].endswith("aw deploy --only template") if words == "" else item["command"] == "", item
    assert words == "" or item["text"].endswith("(qm destroy 9000).") or item["text"].endswith("to ssh."), item


def test_a_job_another_computer_left_on_a_vm_is_said_with_its_logs_line(made, home, tmp_path) -> None:
    job = "0123456789abcdef"
    recorded(made.base, (9012,), job=job)
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "vms"))
    [item] = [item for item in report["attention"] if item["vm"] == "gamma" and job in item["text"]]
    assert "a run on another computer left" in item["text"]
    assert f"aw logs {job}" in item["command"] and item["level"] == "todo"


def test_another_computer_s_run_on_a_vm_is_said_as_a_run_from_it_since_its_start(made, home, tmp_path) -> None:
    # Card G22: the line a run of another computer leaves on gamma, its computer's ID none of this state folder's.
    job = "0123456789abcdef"
    line = f"{job} from laptop.local (computer 0a1b2c3d4e5f6071), pid 4242, since 2026-11-29T10:00:00Z"
    recorded(made.base, (9012,), job=line)
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "vms"))
    [item] = [item for item in report["attention"] if item["vm"] == "gamma" and job in item["text"]]
    assert item["text"].startswith("a run from laptop.local since 2026-11-29T10:00:00Z is changing it")
    assert f"aw logs {job}" in item["command"] and item["level"] == "todo"


def test_a_lost_job_of_this_computer_s_is_said_as_lost(monkeypatch, tmp_path) -> None:
    reader = status_pool.Pool(_given(tmp_path))
    reader.read[9010] = status_pool._Read({"vmid": 9010, "name": "alpha"}, {"job": "fedcba9876543210"})
    monkeypatch.setattr(status_pool.jobs, "find", lambda folder, job: object())
    monkeypatch.setattr(status_pool.jobs, "state", lambda found: "lost")
    [item] = reader._jobs([{"vmid": 9010, "name": "alpha"}])
    assert item["level"] == "problem" and "(lost)" in item["text"]
    assert item["command"].startswith("aw logs fedcba9876543210")
    monkeypatch.setattr(status_pool.jobs, "state", lambda found: "succeeded")
    assert reader._jobs([{"vmid": 9010, "name": "alpha"}]) == []


def test_a_vm_with_no_host_key_filed_here_is_never_dialled(made, home, tmp_path) -> None:
    # alpha a stand-in machine its agent reports, its record naming its identity, and no key of it filed here.
    alpha = machine(tmp_path / "machines", "alpha")
    planted(made.base, 9010, alpha)
    recorded(made.base, (9010,))
    ran = _aw(made, home, tmp_path, "--json", first=ssh_stand_in(tmp_path / "ssh", [alpha]))
    report = _report(ran)
    running = [vm["name"] for vm in report["vms"] if vm["status"] == "running"]
    assert running == ["alpha", "beta"]
    # Its way on names the program by the checkout's long path, past a field's limit, and is kept whole.
    assert len(f"{tmp_path / LONG}/made/checkout/aw deploy alpha") > model.FIELD_LIMIT
    for name in running:
        said = [item for item in report["attention"] if item["vm"] == name and "no host key" in item["text"]]
        assert said and said[0]["level"] == "unread", report["attention"]
        assert f"aw deploy {name} --only provision" in said[0]["command"], said
    assert alpha.calls() == []


def test_a_machine_s_sign_ins_system_and_work_are_read_by_status_s_own_probe(made, home, tmp_path) -> None:
    """aw status sends its probe to a VM whose key is filed here, and its sign-ins, its system and its work are read of
    the machine itself: Claude Code's and gh's logins, the system its own files give, its checkout's commit on no
    remote. The stand-in ssh refused the probe's sudo, named by its path, so no test read a machine's sections (X65)."""
    ready = {key: CASES["ready"][key] for key in ("claude", "login", "units", "gh")}
    alpha = machine(tmp_path / "machines", "alpha", projects=True, **ready)
    planted(made.base, 9010, alpha)
    recorded(made.base, (9010,))
    filed(alpha, home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS)
    first = ssh_stand_in(tmp_path / "ssh", [alpha])
    ran = _aw(made, home, tmp_path, "alpha", "--json", "--only", "sign-ins,system,work", first=first)
    report = _report(ran)
    assert ran.returncode == report["exit"], ran.stderr[-2000:]
    [vm] = report["vms"]
    ssh = vm["ssh"]
    assert ssh["reached"] and ssh["claude"]["login_stored"] and ssh["claude"]["version"] == ready["claude"], ssh
    assert ssh["github"]["signed_in"] and ssh["github"]["account"] == "octocat", ssh["github"]
    assert ssh["system"]["load"] == [0.42, 0.31, 0.2] and ssh["system"]["upgrades"] == 0, ssh["system"]
    assert ssh["work"]["repositories"][0]["commits_on_no_remote"] == 1, ssh["work"]
    # Read as the VM user by the machine's own sudo, never this computer's.
    assert [call["outcome"] for call in alpha.sudo_calls()] == ["ran"], alpha.sudo_calls()


def test_a_claude_code_npm_installed_is_found_by_status_s_own_probe(made, home, tmp_path) -> None:
    alpha = machine(tmp_path / "machines", "alpha", login=True)
    package = alpha.directory / "lib" / "node_modules" / "@anthropic-ai" / "claude-code"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"version": "2.1.400"}')
    (alpha.bin / "claude").unlink()
    (alpha.bin / "claude").symlink_to(package / "cli.js")
    planted(made.base, 9010, alpha)
    recorded(made.base, (9010,))
    filed(alpha, home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS)
    words = ("alpha", "--json", "--only", "sign-ins", "--set", "claude_code_install_method=npm")
    report = _report(_aw(made, home, tmp_path, *words, first=ssh_stand_in(tmp_path / "ssh", [alpha])))
    claude = report["vms"][0]["ssh"]["claude"]
    assert claude["installed"] and claude["version"] == "2.1.400", claude
    assert not [item for item in report["attention"] if "Claude Code is not installed" in item["text"]]


@pytest.mark.parametrize("entry", [False, True], ids=["set", "this-computer-s-file"])
def test_a_vm_s_cloud_init_keys_are_no_drift_on_aw_s_road(made, home, tmp_path, entry) -> None:
    """Card G50: the account's keys are read of the VM (below), never Proxmox's cloud-init copy, which configure never
    changes (X42: every VM said its keys differ). X50's fault 3, keys cut before they were compared, is gone with it;
    the keys set, or this computer's key file of two lines (review 298, finding 1), give no drift either way."""
    keys = [f"{ED25519}{'a' * 43} dev@mac", f"ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQ{'c' * 500} dev@laptop"]
    for vmid, has in ((9010, keys), (9011, [keys[0], f"{keys[1]}2"])):
        sent = urllib.parse.quote("\n".join(has), safe="")
        _pve(made.base, "PUT", f"nodes/pve/qemu/{vmid}/config", sshkeys=sent)
    words = () if entry else ("--set", f"vm_ssh_public_keys={json.dumps(keys)}")
    if entry:
        (home / ".ssh").mkdir(mode=0o700, exist_ok=True)
        (home / ".ssh" / "id_ed25519.pub").write_text("\n".join(keys) + "\n")
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "vms", *words))
    drift = {vm["name"]: vm["drift"]["cloud_init"] for vm in report["vms"][:2]}
    assert "SSH keys" not in drift["alpha"] and "SSH keys" not in drift["beta"], drift
    assert not [item for item in report["attention"] if "SSH keys" in item["text"]], report["attention"]


def test_a_listed_key_missing_from_the_vm_user_s_account_is_said_with_its_configure_line(made, home, tmp_path) -> None:
    """Card G50: the probe reads the account's authorized_keys and compares each listed key by its type and base64;
    one there behind options and under another comment is there, one missing is said by its fingerprint, with the
    configure that puts it there. Card J19: a key line of the files sshd reads that no list names, one added by hand,
    one in authorized_keys2 and (card J19a) one alone in a third file its sshd -T names, each named by its fingerprint
    and file in one line, with deploy --remove-key's form; every file as it was. The stand-in sshd answers where its
    stand-in sudo set SUDO_USER, as real sshd answers root alone; that the root parent asks it, for the VM user's
    account, is test_aw_guest_helper.py's (review 508's H1)."""
    held, gone, own, second, third = (_made_up_key() for _ in range(5))
    alpha = machine(tmp_path / "machines", "alpha")
    (alpha.directory / "authorized-keys-file").write_text(".ssh/authorized_keys .ssh/authorized_keys2 %h/.ssh/third\n")
    planted(made.base, 9010, alpha)
    recorded(made.base, (9010,))
    filed(alpha, home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS)
    (alpha.home / ".ssh").mkdir(parents=True, exist_ok=True)
    (alpha.home / ".ssh" / "authorized_keys").write_text(
        f'no-pty,from="10.0.0.1" {held} other@comment\n{own} by-hand\n'
    )
    (alpha.home / ".ssh" / "authorized_keys2").write_text(f"{held} listed\n\n{second} in-the-second\r\n")
    (alpha.home / ".ssh" / "third").write_text(f"{third} only-here\n")
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in (alpha.home / ".ssh").iterdir()}
    listed = [f"{held} dev@mac", f"{gone} dev@laptop"]
    words = ("alpha", "--json", "--only", "access", "--set", f"vm_ssh_public_keys={json.dumps(listed)}")
    report = _report(_aw(made, home, tmp_path, *words, first=ssh_stand_in(tmp_path / "ssh", [alpha])))
    missing, by_hand, unlisted, alone = (guest_keys.parsed(one).fingerprint for one in (gone, own, second, third))
    named = [
        {"file": ".ssh/authorized_keys", "fingerprint": by_hand},
        {"file": ".ssh/authorized_keys2", "fingerprint": unlisted},
        {"file": "%h/.ssh/third", "fingerprint": alone},
    ]
    assert report["vms"][0]["ssh"]["keys"] == {"missing": [missing], "unlisted": named}, report["vms"][0]["ssh"]
    [item] = [item for item in report["attention"] if "a key of vm_ssh_public_keys" in item["text"]]
    assert item["level"] == "todo" and f"a key of vm_ssh_public_keys is not on its account ({missing})" in item["text"]
    assert item["command"].endswith("aw deploy alpha --only configure"), item
    [item] = [item for item in report["attention"] if "no list names" in item["text"]]
    every = f"({by_hand} in .ssh/authorized_keys, {unlisted} in .ssh/authorized_keys2, {alone} in %h/.ssh/third):"
    assert item["level"] == "todo" and f"3 key lines of its account that no list names log in {every}" in item["text"]
    assert "aw deploy alpha --only configure --remove-key <" in item["text"], item
    # sshd -T asked once, under the stand-in sudo, for the account's sessions from the loopback.
    asked = (alpha.directory / "sshd.log").read_text().splitlines()
    assert asked[:2] == ["-T", "-C"] and asked[2].endswith(",host=127.0.0.1,addr=127.0.0.1") and len(asked) == 3
    after = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in (alpha.home / ".ssh").iterdir()}
    assert after == before


def test_the_keys_read_is_said_as_the_account_s_keys_or_as_not_read_and_today_s_reads_none() -> None:
    fingerprint = guest_keys.parsed(_made_up_key()).fingerprint
    settings = {"vpn": ""}
    most = [{"file": ".ssh/authorized_keys2", "fingerprint": fingerprint}] * found.UNLISTED_MOST
    not_one = {"unread": "its answer could not be read: its count of key lines past those named is not one"}
    not_a_line = {
        "unread": "its answer could not be read: its words of sshd are not a line where the default files were read"
    }
    for user, keys in (
        (
            {"keys": {"missing": [], "unlisted": most, "unlisted_more": 3}},
            {"missing": [], "unlisted": most, "unlisted_more": 3},
        ),
        ({"keys": {"missing": [], "unlisted": most[:1], "unlisted_more": 3}}, not_one),
        ({"keys": {"missing": [], "unlisted": most, "unlisted_more": True}}, not_one),
        ({"keys": {"missing": [], "unlisted": most, "unlisted_more": -1}}, not_one),
        ({"keys": {"missing": [fingerprint]}}, {"missing": [fingerprint]}),
        ({"keys": {"missing": []}}, {"missing": []}),
        ({"keys": {"missing": [], "unlisted": []}}, {"missing": []}),
        (
            {"keys": {"missing": [], "unlisted": [{"file": ".ssh/authorized_keys2", "fingerprint": fingerprint}]}},
            {"missing": [], "unlisted": [{"file": ".ssh/authorized_keys2", "fingerprint": fingerprint}]},
        ),
        (
            {"keys": {"missing": [], "unlisted": [{"file": "%h/keys file", "fingerprint": fingerprint}]}},
            {"unread": "its answer could not be read: its key lines are not a list of files and fingerprints"},
        ),
        ({"keys": {"missing": [], "defaults": True}}, {"missing": [], "defaults": True}),
        (
            {"keys": {"missing": [], "unlisted": [{"file": "%h/.ssh/clés", "fingerprint": fingerprint}]}},
            {"missing": [], "unlisted": [{"file": "%h/.ssh/clés", "fingerprint": fingerprint}]},
        ),
        (
            {"keys": {"missing": [], "unlisted": [{"file": "%h/\x1b[2Jkeys", "fingerprint": fingerprint}]}},
            {"unread": "its answer could not be read: its key lines are not a list of files and fingerprints"},
        ),
        (
            {"keys": {"missing": [], "defaults": True, "sshd_said": "\x1b[31mMatch LocalPort\tstops it\n" + "x" * 200}},
            {"missing": [], "defaults": True, "sshd_said": "Match LocalPort stops it " + "x" * 94 + "…"},
        ),
        (
            {"keys": {"missing": [], "defaults": True, "sshd_said": ""}},
            {"missing": [], "defaults": True, "sshd_said": "it said nothing"},
        ),
        (
            {"keys": {"missing": [], "sshd_said": "it named no file"}},
            not_a_line,
        ),
        (
            {"keys": {"missing": [], "defaults": True, "sshd_said": ["two", "lines"]}},
            not_a_line,
        ),
        (
            {"keys": {"missing": [], "defaults": "yes"}},
            {"unread": "its answer could not be read: its mark of the default files is not true or false"},
        ),
        (
            {"keys": {"missing": ["SHA256:short"]}},
            {"unread": "its answer could not be read: its keys are not a list of fingerprints"},
        ),
        ({"keys": {"failed": True, "msg": "it took longer than 25 s"}}, {"unread": "it took longer than 25 s"}),
        ({}, None),
    ):
        part = found.ssh_found({"user": user, "root": {}}, settings, "alpha", "192.0.2.9", [], False)
        assert part.get("keys") == keys and "keys" not in part["unread"], part
    road = {"lines": status_inputs.lines("")}
    two = {"ssh": {"reached": True, "keys": {"missing": [fingerprint, guest_keys.parsed(_made_up_key()).fingerprint]}}}
    [said] = [one for one in _said(road, two) if "vm_ssh_public_keys" in one]
    assert said.startswith("2 keys of vm_ssh_public_keys are not on its account") and "--only configure" in said
    # Review 497, L4: one line logs in; past UNLISTED_MOST the line says how many more.
    one = {"ssh": {"reached": True, "keys": {"missing": [], "unlisted": most[:1]}}}
    [said] = [each for each in _said(road, one) if "no list names" in each]
    assert said.startswith(f"a key line of its account that no list names logs in ({fingerprint} in .ssh/"), said
    assert "were read" not in said
    # Card J19a: where sshd named no files (asked as the account alone), the line says only the default two were read.
    alone = {"ssh": {"reached": True, "keys": {"missing": [], "unlisted": most[:1], "defaults": True}}}
    [said] = [each for each in _said(road, alone) if "no list names" in each]
    only = "; only .ssh/authorized_keys and .ssh/authorized_keys2 were read, as sshd tells root alone which files it"
    assert f"authorized_keys2){only} reads: add each of yours" in said, said
    # Review 508's M1: where root asked and sshd -T did not answer, a line of its own says so with sshd's words,
    # whether or not a key line was named, and the line naming one gives no reason of root's.
    stopped = "sshd -T said: 'Match LocalPort' in configuration but 'lport' not in connection test specification."
    unasked = (
        f"the files sshd reads for its account could not be asked, as {stopped}: only .ssh/authorized_keys and"
        " .ssh/authorized_keys2 were read for its key lines"
    )
    for shown in ({}, {"unlisted": most[:1]}):
        failed = {"ssh": {"reached": True, "keys": {"missing": [], **shown, "defaults": True, "sshd_said": stopped}}}
        said = _said(road, failed)
        # Review 514's M1: its level is unread, which status's exit reads.
        levels = [item["level"] for item in _attention(road, failed) if item["text"].startswith(unasked)]
        assert levels == ["unread"], (levels, said)
        assert len([each for each in said if "no list names" in each]) == len(shown), said
        assert not [each for each in said if "tells root alone" in each], said
    many = {"ssh": {"reached": True, "keys": {"missing": [], "unlisted": most, "unlisted_more": 3}}}
    [said] = [each for each in _said(road, many) if "no list names" in each]
    assert said.startswith("67 key lines of its account that no list names log in (") and ", and 3 more):" in said
    unread = {"ssh": {"reached": True, "keys": {"unread": "it took longer than 25 s"}}}
    assert "its account's authorized keys were not read: it took longer than 25 s " in _said(road, unread)
    for nothing in ({"ssh": {"reached": True, "keys": {"missing": []}}}, {"ssh": {"reached": True}}):
        assert not [one for one in _said(road, nothing) if "keys" in one]
    # A repair's new cloud-init instance keeps an aw VM's host keys (card F22's drop-in): said so on aw's road alone.
    drift = {"cloud_init": ["user"]}
    command = model._drift_item({"name": "alpha"}, drift, road)["command"]
    assert "runs as a new cloud-init instance)" in command and "regenerates" not in command, command
    assert "which regenerates its SSH host keys)" in model._drift_item({"name": "alpha"}, drift, {})["command"]
    # Reviews 304 and 308: a VM whose first deploy did not finish may have no drop-in yet (its image's or a configure
    # of some parts may have written it), so a new instance may make it new keys.
    unfinished = model._drift_item({"name": "alpha", "unfinished": True}, drift, road)["command"]
    assert "which may regenerate its SSH host keys)" in unfinished, unfinished


def test_a_vm_whose_key_was_filed_on_another_computer_is_told_how_this_one_takes_it(tmp_path) -> None:
    # X50's faults 1 and 2: a run from here takes the fleet's key from its vault; where that holds none, none is taken.
    reader = status_pool.Pool(_given(tmp_path) | {"vault_keys": frozenset({IDENTITY})})
    reader.read[9010] = status_pool._Read({"vmid": 9010, "name": "alpha"}, {"keyed": block.YES})
    said, way = reader.unkeyed(None, "alpha", {}, IDENTITY)
    assert "the first run from here that reaches it, files it" in said and way == "aw deploy alpha --only provision"
    said, way = reader.unkeyed(None, "alpha", {}, UNKEPT)
    assert len(said) <= model.FIELD_LIMIT and "neither here nor in the fleet's vault" in said, said
    assert way.startswith("on the computer that made it, aw deploy alpha --only provision;") and "folder" in way, way

    # Another VM's record says nothing of one never keyed (review 298's finding 6).
    reader.read[9011] = status_pool._Read({"vmid": 9011, "name": "beta"}, {})
    said, way = reader.unkeyed(None, "beta", {}, UNKEPT)
    assert "fleet's vault" not in said and way == "aw deploy beta --only provision", (said, way)


def test_a_known_hosts_file_that_cannot_be_read_is_said_with_its_path_never_as_no_key_filed(tmp_path) -> None:
    reader = status_pool.Pool(_given(tmp_path))
    known = Path(reader.known_hosts)
    known.write_text("")
    known.chmod(0)
    said, way = reader.unkeyed(None, "alpha", {}, IDENTITY)
    assert said.startswith(f"{known} cannot be read (Permission denied)") and way == "", said


def test_a_changed_host_key_is_put_in_its_line_s_place_and_never_taken_out_where_the_vault_would_give_it_back() -> None:
    vm, ssh = {"name": "alpha", "key_alias": "agent-warehouse-x"}, {"refusal": "changed"}
    _, way = model._ssh_refusal(vm, ssh, {"lines": {"configure": "aw deploy alpha"}, "known_hosts": "/k"})
    assert "ssh-keygen -R" not in way and "on the line that begins agent-warehouse-x in /k" in way, way
    # X42: a VM keeps its host keys over a rename once a configure or its image wrote card F22's drop-in.
    said, way = model._ssh_refusal(vm, ssh, {"lines": {"configure": "aw deploy alpha"}, "known_hosts": "/k"})
    renamed = "renamed before a configure or its image set it to keep its keys"
    assert f"alpha was {renamed}," in said and f"If alpha was {renamed}, its" in way, (said, way)


def test_a_pool_s_mark_that_refuses_this_computer_s_changes_is_a_problem_said(tmp_path) -> None:
    # X25's fault 4: every change was refused, and status said nothing is wrong.
    for comment, said in (
        (mark.Mark(FLEET, mark.NONE).line, ""),
        ("", "carries no mark of a fleet"),
        (mark.Mark(ANOTHER, mark.NONE).line, "names another fleet"),
        (mark.Mark(FLEET, ANOTHER).line, "this fleet has a control VM"),
        (mark.Mark(FLEET, mark.NONE).line * 2, "mark"),
    ):
        reader = status_pool.Pool(_given(tmp_path))
        answer = {"status": 200, "json": {"data": [{"comment": comment, "members": []}]}}
        api = SimpleNamespace(later=lambda asked, answer=answer: answer)
        assert reader.members(None, api, [], lambda future: future) == []
        assert [item["level"] for item in reader.said] == (["problem"] if said else []), comment
        assert all(said in item["text"] and "error" not in item["text"] for item in reader.said), reader.said


# ------------------------------------------------------------------------------------------ the refusals ----


def test_every_refusal_of_status_s_exits_as_the_parser_s_does(made, home, tmp_path) -> None:
    """A refusal of aw status before it reads anything exits 1, EXITS' refused, as today's recipe's checks do: a section
    it has not got (the parser's) and a host the fleet has not got (the handler's), each a path of its own."""
    for words in (("--only", "nonsense"), ("--host", "elsewhere")):
        ran = _aw(made, home, tmp_path, *words)
        assert (ran.returncode, ran.stdout) == (EXITS["refused"], ""), (words, ran.stderr)
        assert ran.stderr.startswith("error: "), ran.stderr


# ------------------------------------------------------------------------------------------ the ways on ----

# What a person of the new engine's fleet has not got: today's files and settings, and today's program.
TODAY_S = re.compile(r"local\.yml|hosts\.yml|vault\.yml|ansible|inventory|\bjust\b|vault_|proxmox_api_")
# What was read of alpha for each way on of a VM's, by its key in status_inputs.ways.
READ = {
    "keys": {"ssh": {"unreachable": "Permission denied (publickey).", "refusal": "denied"}},
    "jump": {"ssh": {"unreachable": "timed out", "refusal": "timeout", "jump": "me@192.0.2.1"}},
    "disk": {"api": {"state": "running", "root": {"used": 95 * 1024**3, "total": 100 * 1024**3}}},
    "tailscale_key": {"ssh": {"reached": True, "tailscale": {"enabled": True, "case": "would-join"}}},
}
# Why Proxmox was not read, by its way's key: what the client raised.
UNREAD: dict[str, Exception] = {
    "proxmox_address": TimedOut("no answer within 10 s"),
    "proxmox_token": client.Denied(401, "GET version"),
    "proxmox_misnamed": client.Unverified("Hostname mismatch", 62),
    "proxmox_certificate": client.Unverified("unable to get local issuer certificate", 20),
    "proxmox_expired": client.Unverified("certificate has expired", client.EXPIRED),
    "proxmox_clock": client.Unverified("certificate is not yet valid", client.NOT_YET_VALID),
    "proxmox_privileges": client.Denied(403, "GET nodes/pve/qemu/9010/config"),
}
# What each way on says on aw's road, in words of this test's own, by its key in status_inputs.ways. {on} is the host's
# flag, where a fleet has more than one.
SAYS = {
    "keys": "aw settings vm_ssh_public_keys{on} shows them",
    "jump": "check that jump in client.yml, for every VM or under machines for this one, or take it out",
    "disk": "free space on alpha, or grow its disk in Proxmox (the VM's Hardware) and restart it",
    "tailscale_key": "tailscale_auth_key joins it",
    "proxmox_address": "check the address in fleet/hosts/nuc/host.yml",
    "proxmox_token": "aw vault token --host nuc puts a wrong secret right",
    "proxmox_privileges": "aw init --host nuc at a terminal",
    "proxmox_misnamed": "or have aw init --host nuc keep the node's own certificate as the host's anchor",
    "proxmox_expired": "renew it on the Proxmox host",
    "proxmox_clock": "if this computer's clock is behind, set it right",
    "proxmox_certificate": "aw init --host nuc reads the host's own",
}


def _answering(tmp_path: Path, failure: Exception) -> status_pool.Pool:
    """The reader, its client failing each read with failure."""

    def read(path, query, deadline):
        assert deadline == 10, "a host that never answers holds the report no longer than today's"
        raise failure

    return status_pool.Pool({**_given(tmp_path), "client": SimpleNamespace(read=read)})


def _unread(sends, settings: dict, vms: bool) -> dict:
    """The fleet status's engine lands where every read is answered as sends says; with vms, where the listing is read
    and a VM's configuration is not."""
    landed: dict = {}
    fleet = {"hosts": [], "ssh_config": False, "template_name": "", "storage": ""}
    reader = SimpleNamespace(
        sends=lambda: sends,
        members=lambda run, api, data, waited: [],
        ready=lambda item: None,
        later=lambda run, requested: [],
        fleet=lambda run, fleet, results: fleet,
        machines=lambda run, fleet: fleet,
    )
    run = SimpleNamespace(settings=settings, fleet=fleet, names=[], reader=reader, clean=lambda value: value)
    run.screen = SimpleNamespace(land=lambda host, part: landed.update(part["fleet"]))
    run.probes = lambda count: engine._pool(1)
    refused = [{"item": {"kind": "config", "vmid": 9010}, **sends("nodes/pve/qemu/9010/config")}]
    run.reach_each = lambda *args: (engine._denied(refused), [])
    run.unread = functools.partial(engine.Run.unread, run)
    run.landed = functools.partial(engine.Run.landed, run)
    run.start_listed = lambda: None
    listed = {"status": 200, "json": {"data": []}}
    api = engine.Proxmox((lambda path: listed) if vms else sends)
    try:
        # Where a read is refused it ends the run's connections, for good: never this process's, for the next test.
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(reach, "_over", threading.Event())
            engine.Run.read_fleet(run, api)
    finally:
        api.pool.shutdown()
    return landed


def _attention(settings: dict, parts: dict, **fleet) -> list[dict]:
    """Each item of a report of alpha's attention, read as parts, with the settings given."""
    vm = {"name": "alpha", "read": True, "status": "running", "address": "192.0.2.9"}
    whole = {"settings": {"editor_name": "VS Code", "aliases": None, **settings}, "vms": [vm], **fleet}
    return model.status_report({"localhost": {"fleet": whole}, "alpha": parts}, commands=model.LINE_LIMIT)["attention"]


def _said(settings: dict, parts: dict, **fleet) -> list[str]:
    """Each thing to do and why of a report of alpha, read as parts, with the settings given."""
    return [f"{item['text']} {item['command']}" for item in _attention(settings, parts, **fleet)]


def test_every_way_on_status_says_names_the_fleet_s_settings(tmp_path) -> None:
    """Each way on that names a file or a setting, in the model's words or the engine's, is said of the fleet's, its own
    and no other's (SAYS), and a certificate that did not verify never with a way out through checking nothing. Every
    way the settings give is reached."""
    assert sorted([*READ, *UNREAD]) == sorted(SAYS)
    for host in ("", "nuc"):
        road = {"lines": status_inputs.lines(host), "ways": status_inputs.ways("nuc", host)}
        assert set(road["ways"]) == set(SAYS)
        for key, words in SAYS.items():
            if key in READ:
                aw = _said(road, READ[key])
            else:
                landed = _unread(_answering(tmp_path, UNREAD[key]).ask, road, key == "proxmox_privileges")
                aw = _said(landed["settings"], {}, proxmox=landed["proxmox"])
            said = "\n".join(aw)
            assert not TODAY_S.search(said), (key, said)
            if isinstance(UNREAD.get(key), client.Unverified):
                assert "false" not in said and "delete" not in said, (key, said)
            on = f" --host {host}" if host else ""
            assert [each for each, words in SAYS.items() if words.format(on=on) in said] == [key], said


def test_a_token_refused_or_a_host_unanswered_is_said_by_its_way_alone(tmp_path) -> None:
    """Where Proxmox refuses the token or does not answer, the engine gives the way's key and no words of its own: the
    fleet's settings say what to do (status_inputs.ways), and nothing names a setting no fleet has (review 431's L7:
    the engine's own words named 2.x's settings and inventory file)."""
    for key in ("proxmox_token", "proxmox_address"):
        landed = _unread(_answering(tmp_path, UNREAD[key]).ask, {}, False)
        assert (landed["settings"]["proxmox_hint"], landed["settings"]["proxmox_way"]) == ("", key), landed["settings"]


def test_every_read_is_the_reader_s_and_one_failed_or_refused_is_that_read_alone(tmp_path) -> None:
    """status's engine sends no request of its own: its Proxmox is built on the reader's sends or not at all (review
    432's M4: its own GET could turn certificate checks off). A read the client fails or Proxmox refuses is that read's
    result, never the run's end."""
    with pytest.raises(TypeError):
        engine.Proxmox()  # type: ignore[call-arg]
    # No module of status/ imports a way to send one (review 433's L4).
    for module in sorted(Path(engine.__file__).parent.glob("*.py")):
        tree = ast.parse(module.read_text())
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        imported |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        assert not {name.split(".")[0] for name in imported} & {"http", "socket", "ssl", "urllib"}, module.name
    for failure, result in (
        (TransportError("the answer was cut short"), {"status": -1, "msg": "the answer was cut short"}),
        (client.Refused(500, "Oops", "GET nodes/pve/qemu/9010/config"), {"status": 500, "msg": "HTTP Error 500: Oops"}),
    ):
        api = engine.Proxmox(_answering(tmp_path, failure).ask)
        try:
            got = api.later("nodes/pve/qemu/9010/config").result()
        finally:
            api.pool.shutdown()
        assert {key: got.get(key) for key in ("status", "msg", "json")} == {**result, "json": None}, got


def test_the_grant_lines_name_the_role_the_user_and_the_token_aw_init_makes() -> None:
    """status's names for what aw init makes are engine/access.py's, which it may not import: the role holds Sys.Audit
    and init grants it on its node to the user and to the token, so the line of a host of one node, which sends a
    person to aw init, says what init does there (review 431's M3: the lines named 2.x's role, given to the user)."""
    assert proxmox.ACCESS_ROLE == access.ROLE
    made = access.objects(access.Host(FLEET, "pve", "local-lvm", ("vmbr0",)))
    [role] = [each for each in made if isinstance(each, access.Role) and each.name == access.ROLE]
    full_id = f"{access.USER}!{access.TOKEN}"
    assert "Sys.Audit" in role.privileges, role
    granted = {(each.path, each.role, each.subject) for each in made if isinstance(each, access.Grant)}
    assert {("/nodes/pve", access.ROLE, who) for who in (access.USER, full_id)} <= granted
    said, run = proxmox.proxmox_read_grant("pve", access.USER, access.TOKEN, " --host nuc")
    assert full_id in said and run.startswith("aw init --host nuc,") and f"role {access.ROLE} " in run, run


def test_a_node_s_grant_lines_run_as_root_let_the_token_read_its_figures(held, home, tmp_path) -> None:
    """A node of a cluster whose figures the token cannot read is said with the commands that grant them; run as
    Proxmox's command line runs them (pveum's role modify is PUT /access/roles/<role>, its acl modify PUT /access/acl)
    by root, the fake's own token here, the token reads them and the lines are gone (review 431's M3: a grant to the
    user alone never reaches a token with privilege separation)."""

    def pve_node() -> dict:
        report = _report(_aw(held, home, tmp_path, "--json", "--only", "capacity"))
        [node] = [one for one in report["capacity"] if one["node"] == "pve"]
        return node

    node = pve_node()
    assert node["read"] is False, node
    commands = [shlex.split(line) for line in node["grant"] if line.startswith("pveum ")]
    assert [words[:3] for words in commands] == [["pveum", "role", "modify"], ["pveum", "acl", "modify"]], node
    for words in commands:
        given = {option.removeprefix("--"): value for option, value in zip(words[4::2], words[5::2], strict=True)}
        if words[1] == "role":
            _pve(held.base, "PUT", f"access/roles/{words[3]}", **given)
        else:
            _pve(held.base, "PUT", "access/acl", path=words[3], **given)
    node = pve_node()
    assert (node["read"], node["grant"]) == (True, []), node


def test_a_host_too_old_for_the_engine_is_said_so_and_never_as_no_answer(tmp_path) -> None:
    landed = _unread(_answering(tmp_path, client.TooOld("8.4")).ask, {}, False)
    assert landed["proxmox"]["unread"].startswith("this Proxmox host runs Proxmox VE 8.4"), landed


def test_a_vm_with_no_host_key_filed_is_told_of_no_release_before_the_fleet_s_on_aw_s_road() -> None:
    refused = {"ssh": {"unreachable": "Host key verification failed.", "refusal": "unknown"}}
    road = {"lines": status_inputs.lines(""), "ways": status_inputs.ways("nuc", "")}
    aw, today = "\n".join(_said(road, refused)), "\n".join(_said({}, refused))
    assert "2.6" not in aw and "aw deploy alpha --only configure" in aw and not TODAY_S.search(aw), aw
    assert "aw deploy alpha --only ssh-config carries over one this machine kept by its address before 2.6" in today


def test_a_vm_joined_the_tailnet_before_where_its_record_says_so_and_never_by_a_tag(tmp_path) -> None:
    # 2.x's status read it from a tag, <label>-tailscale; the record's joined (engine/record.py) is 3.0's.
    pool = status_pool.Pool(_given(tmp_path))
    pool.read[9010] = SimpleNamespace(fields={"joined": ("tailscale",)})
    pool.read[9011] = SimpleNamespace(fields={"joined": ()})
    assert pool.joined(None, {"vmid": 9010, "tags": ""})
    assert not pool.joined(None, {"vmid": 9011, "tags": "agent-warehouse;agent-warehouse-tailscale"})
    assert not pool.joined(None, {"vmid": 9012, "tags": "agent-warehouse-tailscale"})


def test_a_disk_smaller_than_the_settings_ask_is_no_drift_where_no_repair_resizes_it(tmp_path) -> None:
    wanted = {"drift": {"cores": 4, "disk": "64G"}}
    asked = status_pool.Pool(_given(tmp_path)).wanted(None, wanted, {"vmid": 9010}, None)
    drift = proxmox.proxmox_vm_drift({"cores": 2, "scsi0": "local-lvm:vm-9010-disk-0,size=32G"}, asked)
    assert [one["setting"] for one in drift["hardware"]] == ["cores"], drift


def test_cloud_init_s_user_is_the_record_s_and_the_setting_s_only_where_there_is_no_record(tmp_path) -> None:
    """Card F23 (review 367's L4): a VM keeps the account it was made with, so its record's automation account, or
    vm_user where the record names none, is what cloud-init's user should be, whatever the setting says now."""
    wanted = {"drift": {"ciuser": "aw"}, "sized_tag": "", "asked": {"user": "dev"}}
    pool = status_pool.Pool(_given(tmp_path))
    pool.read[9010] = status_pool._Read({"vmid": 9010, "name": "delta"}, {"stage": "finished", "automation": "bot"})
    pool.read[9011] = status_pool._Read({"vmid": 9011, "name": "echo"}, {"stage": "finished"})
    said = {number: pool.wanted(None, wanted, {"vmid": number}, None)["ciuser"] for number in (9010, 9011, 9012)}
    assert said == {9010: "bot", 9011: "dev", 9012: "aw"}


def test_a_vm_s_row_names_the_automation_account_its_record_names_which_a_controller_logs_in_as(tmp_path) -> None:
    """Review 646's H1: status's VM row carries its record's automation account ("" where the record names none), the
    account a controller's reach logs in as (control/service/opened.py's found); a VM with no record has none."""
    pool = status_pool.Pool(_given(tmp_path))
    pool.read[9010] = status_pool._Read({"vmid": 9010, "name": "delta"}, {"stage": "finished", "automation": "bot"})
    pool.read[9011] = status_pool._Read({"vmid": 9011, "name": "echo"}, {"stage": "finished"})
    vms = [{"vmid": number, "name": name} for number, name in ((9010, "delta"), (9011, "echo"), (9012, "foxtrot"))]
    rows = {row["name"]: row.get("automation") for row in pool.fleet(None, {"vms": vms}, [])["vms"]}
    assert rows == {"delta": "bot", "echo": "", "foxtrot": None}, rows


def test_a_vm_s_row_says_its_record_s_own_repositories_and_push_which_a_controller_s_mint_narrows_its_token_by(
    tmp_path,
) -> None:
    """status's VM row carries its record's own repositories (own_repos) and push (deploy --repos and --push on), which
    a controller's mint reads through the machine's place (control/service/opened.py's found) as a computer's configure
    reads the record; a record with neither gives none and no push, and a VM with no record says nothing of push. So it
    carries what a run switched off for it (switched_off), which its later runs keep: none where the record keeps none
    or there is no record."""
    pool = status_pool.Pool(_given(tmp_path))
    given = {"stage": "finished", "repositories": ("alpha", "Zeta"), "push": "yes", "switched_off": ("deploy_code",)}
    pool.read[9010] = status_pool._Read({"vmid": 9010, "name": "delta"}, given)
    pool.read[9011] = status_pool._Read({"vmid": 9011, "name": "echo"}, {"stage": "finished"})
    vms = [{"vmid": number, "name": name} for number, name in ((9010, "delta"), (9011, "echo"), (9012, "foxtrot"))]
    rows = {row["name"]: (row.get("own_repos"), row.get("push")) for row in pool.fleet(None, {"vms": vms}, [])["vms"]}
    assert rows == {"delta": (["alpha", "Zeta"], True), "echo": (None, False), "foxtrot": (None, None)}, rows
    switched = {row["name"]: row["switched_off"] for row in pool.fleet(None, {"vms": vms}, [])["vms"]}
    assert switched == {"delta": ["deploy_code"], "echo": [], "foxtrot": []}, switched


# ------------------------------------------------------------------------------------------ the certificate ----


def test_a_host_held_to_its_kept_certificate_is_read_at_an_address_that_certificate_does_not_name(
    home, tmp_path, engine_guard, worker_fleet
) -> None:
    """As every other verb reaches one, at its tailnet address above all; and once what is kept is another certificate,
    nothing is sent and the way on says what reads the host's own."""
    misnamed = proxmox_pki(tmp_path / "misnamed", key_usage=True, address="127.0.0.2")
    other = proxmox_pki(tmp_path / "other", key_usage=True, name="Another Test CA")
    for made in _made(home, tmp_path, misnamed, engine_guard, worker_fleet):
        ran = _aw(made, home, tmp_path, "--json", "--only", "vms")
        report = _report(ran)
        assert ran.returncode == report["exit"] and not report["proxmox"].get("unread"), report["proxmox"]
        assert sorted(vm["name"] for vm in report["vms"]) == sorted(LISTED)
        layout = hosts.Layout(paths.home(REPO))
        state = layout.state(HOST)
        anchor = hosts.Anchor(other["node"], state.fields.trust_kind, trust.pem_fingerprint(other["node"]))
        hosts.write(layout, HOST, state.digest, change=lambda raw: None, anchor=anchor)
        sent = len(_pve_requests(tmp_path / "fake"))
        ran = _aw(made, home, tmp_path, "--json", "--only", "vms")
        report = _report(ran)
        assert ran.returncode == 2 and report["proxmox"]["unread"].startswith("Proxmox's certificate did not verify")
        way = SAYS["proxmox_certificate"].replace("nuc", HOST)
        assert way in report["attention"][0]["command"], report["attention"]
        assert len(_pve_requests(tmp_path / "fake")) == sent


# ------------------------------------------------------------------------------------------ the scopes ----


def test_under_scope_node_a_vm_outside_the_pool_is_read_for_its_disks_alone(made, home, tmp_path) -> None:
    vmid, name = OUTSIDE
    _pve_vm(made.base, vmid, name, ciuser=OUTSIDE_MARK, description=OUTSIDE_MARK)
    # Its disk on local-lvm, which the token's listing of the storage leaves out (it holds no VM.Config.Disk on it).
    config = _pve(made.base, "GET", f"nodes/pve/qemu/{vmid}/config")["data"]
    size = sum(bytes_ for storage, bytes_ in status_pool.disks(config) if storage == "local-lvm")
    sent = len(_pve_requests(tmp_path / "fake"))
    _report(_aw(made, home, tmp_path, "--json", "--only", "vms"))
    asked = [request["path"] for request in _pve_requests(tmp_path / "fake")[sent:]]
    assert not [path for path in asked if path.endswith(f"/qemu/{vmid}/config")]
    # Status keeps no log (lifecycle.md §4.6): a log Ansible's runs are told of is never written by it.
    log = tmp_path / "status.log"
    ran = _aw(made, home, tmp_path, "--json", "--only", "storage", env={"ANSIBLE_LOG_PATH": str(log)})
    assert not log.exists()
    report = _report(ran)
    asked = [request["path"] for request in _pve_requests(tmp_path / "fake")[sent:]]
    assert [path for path in asked if path.endswith(f"/qemu/{vmid}/config")]
    [storage] = [one for one in report["storages"] if one.get("storage") == "local-lvm"]
    assert storage["counted"] == status_pool.FLOOR
    assert size > 0 and storage["provisioned"] - storage["ours"] >= size, (size, storage)
    for text in (ran.stdout, ran.stderr):
        assert OUTSIDE_MARK not in text


def test_under_scope_pool_the_node_s_other_vms_are_not_read_and_a_line_says_so(made, home, tmp_path) -> None:
    vmid, name = OUTSIDE
    _pve_vm(made.base, vmid, name)
    where = paths.home(REPO)
    overrides.set(where, "proxmox_audit_scope", "pool", HOST, overrides.read(where, HOST).host.digest)
    sent = len(_pve_requests(tmp_path / "fake"))
    report = _report(_aw(made, home, tmp_path, "--json", "--only", "vms,storage,capacity"))
    asked = [request["path"] for request in _pve_requests(tmp_path / "fake")[sent:]]
    assert not [path for path in asked if f"/qemu/{vmid}/" in path]
    assert report["others"] == status_pool.NOTHING
    assert {one.get("counted") for one in report["storages"]} == {status_pool.POOL_ALONE}
    [item] = [item for item in report["attention"] if item["vm"] == "proxmox" and "outside pool" in item["text"]]
    assert "proxmox_audit_scope: pool" in item["text"]


# ------------------------------------------------------------------------------------------ in this process ----


def _given(tmp_path: Path) -> dict:
    from claude_vm.pve import template
    from claude_vm.schema.words import Line

    line = Line("deploy", {"only": "template"})
    base = template.Base("agent-warehouse-template", 9000, "pve", ENGINE_POOL, False, line)
    return {
        "client": None,
        "fleet": fleet_record.first(FLEET),
        "host": HOST,
        "host_flag": "",
        "pool": ENGINE_POOL,
        "scope": "node",
        "base": base,
        "want": {},
        "custom": False,
        "seed": False,
        "known_hosts": str(tmp_path / "known_hosts"),
        "jobs": str(tmp_path / "jobs"),
        "vault_keys": frozenset(),
    }


def test_a_vm_s_disks_are_its_disk_keys_sizes_on_a_storage_and_nothing_else() -> None:
    config = {
        "scsi0": "local-lvm:vm-9013-disk-0,size=32G",
        "virtio1": "fast:vm-9013-disk-1,size=512M",
        "ide2": "local:iso/ubuntu.iso,media=cdrom,size=2G",
        "efidisk0": "local-lvm:vm-9013-disk-2,size=4M",
        "scsi3": "local-lvm:vm-9013-disk-3",
        "description": "scsi9: local-lvm:x,size=1T",
        "unused0": "local-lvm:vm-9013-disk-9",
    }
    assert status_pool.disks(config) == [
        ("local-lvm", 32 * 1024**3),
        ("fast", 512 * 1024**2),
        ("local-lvm", 4 * 1024**2),
    ]


def test_the_reader_ranks_its_lines_as_the_model_does_and_ends_with_its_exit(tmp_path) -> None:
    assert status_pool.LEVELS == model.LEVELS
    reader = status_pool.Pool(_given(tmp_path))
    reader.said = [status_pool._item("problem", "delta", "a copy")]
    run = type("Run", (), {"settings": {"tag": "agent-warehouse"}})()
    report = {
        "attention": [
            status_pool._item("todo", "alpha", "no VM tagged agent-warehouse is named omega"),
            status_pool._item("todo", "beta", "sign in"),
        ],
        "vms": [{"name": "alpha"}, {"name": "beta"}],
        "now": 1.5,
        "exit": 0,
    }
    done = reader.report(run, report)
    assert [item["level"] for item in done["attention"]] == ["problem", "todo", "todo"]
    assert done["attention"][1]["text"] == f"no VM of pool {ENGINE_POOL} is named omega"
    counts = {"unread": 0, "problem": 1, "todo": 2}
    assert (done["exit"], done["counts"], done[status_pool.KNOWN_AT]) == (1, counts, 1.5)


def test_the_reader_imports_nothing_the_entry_may_not() -> None:
    # G15's boundary, by the module's own imports: none of the engine's workflows, today's status, pydantic, Ansible
    # or the MCP SDK (test_aw_cli_imports.py holds what a run of aw status loads).
    tree = ast.parse((REPO / "lib" / "claude_vm" / "cli" / "status_pool.py").read_text())
    named = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    named |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    refused = ("claude_vm.engine", "claude_vm.status", "pydantic", "ansible", "mcp")
    assert [name for name in named if name.startswith(refused)] == []
    assert os.path.basename(status_pool.__file__) == "status_pool.py"
