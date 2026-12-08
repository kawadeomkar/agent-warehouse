"""aw status's reader of the fleet, the pool's members and their records (lib/claude_vm/cli/status_pool.py;
docs/architecture/engine.md §16.3), against the fake Proxmox on E4's fleet folder.

The reference is tools/status, which reads the fleet by its tags: run on the same fake, the VMs tagged, then the tags
taken off and the VMs read by aw status as the pool's members by their records, the two reports are the same but for
what DIFFERENT names, each with why. aw status sends GETs alone; a member with no record, or a copy's, is no VM of the
report and is said in a line; a job a record names that this computer has none of is said as another computer's, and a
lost one of its own as lost; a VM with no host key filed here is never dialled; a VM's unapplied change is "not known";
under proxmox_audit_scope: node each VM outside the pool is read for its disks alone, and only where the storage or
capacity section is asked for, so that nothing else of it reaches the report, the JSON or the log; under pool the node's
other VMs are not read at all and a line says so; every line names aw and parses back through the one check; and
nothing of the fleet's folder is written. What aw status imports is held by tests/unit/test_aw_cli_imports.py.
"""

from __future__ import annotations

import ast
import functools
import hashlib
import json
import os
import re
import shlex
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import run_launcher
from aw_machine import _made_up_key, filed, machine, planted, ssh_stand_in
from fleet_fixture import HOST, Template, recorded, refusing_ssh, whole_fleet
from harness import (
    ENGINE_POOL,
    ENGINE_TOKEN,
    ENGINE_USER,
    REPO,
    _env,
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
from test_status import ED25519, status_command, status_root
from test_status_vms import CASES

from claude_vm import proxmox, trust
from claude_vm.cli import parse, status_inputs, status_pool
from claude_vm.fleet import hosts, mark, overrides, paths
from claude_vm.fleet import record as fleet_record
from claude_vm.guest import keys as guest_keys
from claude_vm.pve import client, privileges
from claude_vm.pve import record as block
from claude_vm.schema.words import EXITS, VERBS
from claude_vm.status import engine, found, model, reach
from claude_vm.vendors.transport import TimedOut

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
# What differs between tools/status's report and aw status's, by key, each with why: dropped from both before they are
# compared.
DIFFERENT = {
    "now": "the moment each run read at",
    "read_at": "the moment each run read at",
    "title": "names the moment each run read at",
    "known_at": "aw's document alone has it: the run's own time, a control VM's age of what it shows",
    "unapplied": "aw's rows alone have it: an unapplied change, not known while the record keeps no digest (F28)",
    "made_by_agent": "aw's rows alone have it: the record's mark that an agent's run made the VM (I5)",
    "tags": "the tags taken off for aw status, which reads none",
    "kind": "aw's rows alone have it: a VM's, vm, beside a listed machine's (J4; test_aw_status_machines.py)",
    "uptime": "grows between the two runs",
    "created_ago": "grows between the two runs",
    "built_ago": "grows between the two runs",
    "command": "the line a person types: today's just's, aw's printed whole by the printer (held to aw, and to the one"
    " check, by test_every_line_names_aw_and_parses_back_through_the_one_check)",
}
# The one line of each report the other has no place for, by its subject and words, each with why: today's on what
# of a fleet read by its tags is outside the pool, where aw's fleet is the pool; and aw's on the fake's template,
# judged by pve/template.py's judge (card E11), which refuses it, being no member of the pool with no record of this
# engine's build, where today's compares it with its settings alone.
TODAY_ALONE = ("proxmox", "which guests are members of pool")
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


def _today(made, tmp_path, *words) -> subprocess.CompletedProcess:
    root = status_root(
        tmp_path,
        made.base,
        {
            "proxmox_api_user": ENGINE_USER,
            "proxmox_api_token_id": ENGINE_TOKEN,
            "vault_proxmox_api_token_secret": made.secret,
            "proxmox_node": "pve",
            "proxmox_pool": ENGINE_POOL,
            "proxmox_trust_file": str(made.home / "fleet" / "hosts" / HOST / "proxmox-trust.pem"),
        },
    )
    return subprocess.run(
        status_command(root, None, *words),
        cwd=root,
        env=_env(root),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def _plain(value):
    """value with DIFFERENT's keys dropped, and each line's program named aw: today's just, and aw's path, the
    checkout's launcher the test runs."""
    if isinstance(value, dict):
        return {key: _plain(one) for key, one in value.items() if key not in DIFFERENT}
    if isinstance(value, list):
        return [_plain(one) for one in value]
    if isinstance(value, str):
        return re.sub(rf"(?:\bjust|\S*/checkout/aw) (?={_VERB})", "aw ", value)
    return value


def _untagged(made) -> None:
    for vmid in FLEET_VMS:
        _pve(made.base, "PUT", f"nodes/pve/qemu/{vmid}/config", delete="tags")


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


def test_the_pool_and_its_records_give_today_s_report_of_the_tagged_fleet(made, home, tmp_path) -> None:
    # beta and gamma made two days ago, as alpha was (harness.fake_fleet): a VM made just now has a point of its day
    # more for each minute it lives, and the two reports are read moments apart, often a minute apart.
    for vmid in (9011, 9012):
        _pve(made.base, "PUT", "fake/disk-ctime", vmid=vmid, ctime=int(time.time()) - 2 * 86400)
    # Each disk as large as the settings ask: a smaller one is today's drift, and none of aw's, which resizes none.
    for vmid in FLEET_VMS:
        _pve(made.base, "PUT", f"nodes/pve/qemu/{vmid}/resize", disk="scsi0", size="32G")
    today = _today(made, tmp_path, "--json", "--only", API_ONLY)
    assert today.returncode in (0, 1, 2), today.stderr[-2000:]
    _untagged(made)
    new = _report(_aw(made, home, tmp_path, "--json", "--only", API_ONLY))
    old = json.loads(today.stdout)
    listed = [(vm.get("vmid"), vm.get("name"), vm.get("skipped")) for vm in old["vms"]]
    down = _held_apart(made, old, new)
    assert [vm["name"] for vm in new["vms"]] == [vm["name"] for vm in old["vms"]] == LISTED, listed
    assert sorted(new) == sorted([*old, status_pool.KNOWN_AT]) and down
    assert new[status_pool.KNOWN_AT] == new["now"]
    plain_old, plain_new = _plain(old), _plain(new)
    for plain, (subject, words) in ((plain_old, TODAY_ALONE), (plain_new, AW_ALONE)):
        alone = [item for item in plain["attention"] if item["vm"] == subject and words in item["text"]]
        assert len(alone) == 1, plain["attention"]
        plain["attention"].remove(alone[0])
    differing = {
        key: (plain_old.get(key), plain_new.get(key)) for key in plain_new if plain_old.get(key) != plain_new.get(key)
    }
    assert differing == {}, "\n".join(_where_they_part(plain_old, plain_new))[-4000:]
    assert new["exit"] == old["exit"]


def _where_they_part(old, new, at: str = "") -> list[str]:
    """Each place the two reports differ, by its path, with each side's value cut short."""
    if isinstance(old, dict) and isinstance(new, dict):
        keys = sorted({*old, *new})
        return [line for key in keys for line in _where_they_part(old.get(key), new.get(key), f"{at}.{key}")]
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        pairs = enumerate(zip(old, new, strict=True))
        return [line for i, (one, other) in pairs for line in _where_they_part(one, other, f"{at}[{i}]")]
    return [] if old == new else [f"{at}: today {str(old)[:300]} / aw {str(new)[:300]}"]


def _held_apart(made, old: dict, new: dict) -> list[dict]:
    """DOWN held apart, as its comment says: its row and today's line on it taken out of today's report, aw's line on
    it out of aw's, and it counted among today's other VMs, as aw counts it. Each line taken out, aw's first."""
    taken = []
    for vmid in DOWN:
        [entry] = [one for one in _pve(made.base, "GET", "cluster/resources", type="vm")["data"] if one["vmid"] == vmid]
        subject = f"VMID {vmid}"
        [said] = [item for item in new["attention"] if item["vm"] == subject]
        assert said["level"] == "unread" and "on a node that is down" in said["text"], said
        assert not [vm for vm in new["vms"] if vm.get("vmid") == vmid], new["vms"]
        old["vms"] = [vm for vm in old["vms"] if vm.get("vmid") != vmid]
        today = [item for item in old["attention"] if item["vm"] == subject]
        new["attention"].remove(said)
        for item in today:
            old["attention"].remove(item)
        others = old["others"]
        others["count"] += 1
        others["vcpus"] += int(entry.get("maxcpu") or 0)
        others["mem"] += int(entry.get("maxmem") or 0)
        others["running"] += entry.get("status") == "running"
        others["nodes"] = sorted({*others["nodes"], entry["node"]})
        taken += [said, *today]
    return taken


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
    # one check as the words it was printed from (the code form's placeholders aside, which name no value).
    for host in ("", "nuc"):
        for key, line in status_inputs.lines(host).items():
            words = shlex.split(line)
            assert words[0] == "aw" and (not host or "--host" in words or words[1] == "help"), line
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
    one there behind options and under another comment is there, one added by hand is no matter, one missing is said
    by its fingerprint, with the configure that puts it there."""
    held, gone, own = _made_up_key(), _made_up_key(), _made_up_key()
    alpha = machine(tmp_path / "machines", "alpha")
    planted(made.base, 9010, alpha)
    recorded(made.base, (9010,))
    filed(alpha, home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS)
    (alpha.home / ".ssh").mkdir(parents=True, exist_ok=True)
    (alpha.home / ".ssh" / "authorized_keys").write_text(
        f'no-pty,from="10.0.0.1" {held} other@comment\n{own} by-hand\n'
    )
    listed = [f"{held} dev@mac", f"{gone} dev@laptop"]
    words = ("alpha", "--json", "--only", "access", "--set", f"vm_ssh_public_keys={json.dumps(listed)}")
    report = _report(_aw(made, home, tmp_path, *words, first=ssh_stand_in(tmp_path / "ssh", [alpha])))
    missing = guest_keys.parsed(gone).fingerprint
    assert report["vms"][0]["ssh"]["keys"] == {"missing": [missing]}, report["vms"][0]["ssh"]
    [item] = [item for item in report["attention"] if "vm_ssh_public_keys" in item["text"]]
    assert item["level"] == "todo" and f"a key of vm_ssh_public_keys is not on its account ({missing})" in item["text"]
    assert item["command"].endswith("aw deploy alpha --only configure"), item


def test_the_keys_read_is_said_as_the_account_s_keys_or_as_not_read_and_today_s_reads_none() -> None:
    fingerprint = guest_keys.parsed(_made_up_key()).fingerprint
    settings = {"vpn": ""}
    for user, keys in (
        ({"keys": {"missing": [fingerprint]}}, {"missing": [fingerprint]}),
        ({"keys": {"missing": []}}, {"missing": []}),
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
# Why Proxmox was not read, by its way's key: what the client raised, and what today's own GET says of the same.
UNREAD: dict[str, tuple[Exception, dict]] = {
    "proxmox_address": (TimedOut("no answer within 10 s"), {"msg": "Request failed: timed out"}),
    "proxmox_token": (client.Denied(401, "GET version"), {"status": 401, "msg": "HTTP Error 401: no such token"}),
    "proxmox_misnamed": (
        client.Unverified("Hostname mismatch", 62),
        {"msg": "Request failed: certificate verify failed: Hostname mismatch"},
    ),
    "proxmox_certificate": (
        client.Unverified("unable to get local issuer certificate", 20),
        {"msg": "Request failed: certificate verify failed: unable to get local issuer certificate"},
    ),
    "proxmox_expired": (
        client.Unverified("certificate has expired", client.EXPIRED),
        {"msg": "Request failed: certificate verify failed: certificate has expired"},
    ),
    "proxmox_clock": (
        client.Unverified("certificate is not yet valid", client.NOT_YET_VALID),
        {"msg": "Request failed: certificate verify failed: certificate is not yet valid"},
    ),
    "proxmox_privileges": (client.Denied(403, "GET nodes/pve/qemu/9010/config"), {"status": 403}),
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
    """The fleet today's engine lands where every read is answered as sends says; with vms, where the listing is read
    and a VM's configuration is not."""
    landed: dict = {}
    fleet = {"hosts": [], "ssh_config": False, "template_name": "", "storage": "", "tag_pattern": "none"}
    run = SimpleNamespace(settings=settings, fleet=fleet, names=[], reader=engine.Tagged(), clean=lambda value: value)
    run.screen = SimpleNamespace(land=lambda host, part: landed.update(part["fleet"]))
    run.probes = lambda count: engine._pool(1)
    refused = [{"item": {"kind": "config", "vmid": 9010}, **sends("nodes/pve/qemu/9010/config")}]
    run.reach_each = lambda *args: (engine._denied(refused), [])
    run.unread = functools.partial(engine.Run.unread, run)
    run.landed = functools.partial(engine.Run.landed, run)
    run.start_listed = lambda: None
    listed = {"status": 200, "json": {"data": []}}
    api = engine.Proxmox({}, (lambda path: listed) if vms else sends)
    try:
        # Where a read is refused it ends the run's connections, for good: never this process's, for the next test.
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(reach, "_over", threading.Event())
            engine.Run.read_fleet(run, api)
    finally:
        api.pool.shutdown()
    return landed


def _said(settings: dict, parts: dict, **fleet) -> list[str]:
    """Each thing to do and why of a report of alpha, read as parts, with the settings given."""
    vm = {"name": "alpha", "read": True, "status": "running", "address": "192.0.2.9"}
    whole = {"settings": {"editor_name": "VS Code", "aliases": None, **settings}, "vms": [vm], **fleet}
    report = model.status_report({"localhost": {"fleet": whole}, "alpha": parts}, commands=model.LINE_LIMIT)
    return [f"{item['text']} {item['command']}" for item in report["attention"]]


def test_every_way_on_status_says_names_the_fleet_s_settings_and_today_s_its_own(tmp_path) -> None:
    """Each way on that named a file or a setting of today's, in the model's words or the engine's, is said of the
    fleet's on aw's road, its own and no other's (SAYS), and as before on today's: Proxmox's by the key the engine or
    the reader gives, never by its words. Every way the settings give is reached."""
    assert sorted([*READ, *UNREAD]) == sorted(SAYS)
    for host in ("", "nuc"):
        road = {"lines": status_inputs.lines(host), "ways": status_inputs.ways("nuc", host)}
        assert set(road["ways"]) == set(SAYS)
        for key, words in SAYS.items():
            if key in READ:
                aw, today = _said(road, READ[key]), "\n".join(_said({}, READ[key]))
                assert TODAY_S.search(today), (key, today)
            else:
                failure, todays = UNREAD[key]
                vms = key == "proxmox_privileges"
                landed = _unread(_answering(tmp_path, failure).ask, road, vms)
                aw = _said(landed["settings"], {}, proxmox=landed["proxmox"])
                landed = _unread(lambda path, said=todays: said, {}, vms)
                today = "\n".join(_said(landed["settings"], {}, proxmox=landed["proxmox"]))
                assert landed["settings"]["proxmox_hint"][:100] in today, (key, today)
            said = "\n".join(aw)
            assert not TODAY_S.search(said), (key, said)
            on = f" --host {host}" if host else ""
            assert [each for each, words in SAYS.items() if words.format(on=on) in said] == [key], said


def test_a_host_too_old_for_the_engine_is_said_so_and_never_as_no_answer(tmp_path) -> None:
    landed = _unread(_answering(tmp_path, client.TooOld("8.4")).ask, {}, False)
    assert landed["proxmox"]["unread"].startswith("this Proxmox host runs Proxmox VE 8.4"), landed


def test_a_vm_with_no_host_key_filed_is_told_of_no_release_before_the_fleet_s_on_aw_s_road() -> None:
    refused = {"ssh": {"unreachable": "Host key verification failed.", "refusal": "unknown"}}
    road = {"lines": status_inputs.lines(""), "ways": status_inputs.ways("nuc", "")}
    aw, today = "\n".join(_said(road, refused)), "\n".join(_said({}, refused))
    assert "2.6" not in aw and "aw deploy alpha --only configure" in aw and not TODAY_S.search(aw), aw
    assert "just deploy alpha --only ssh-config carries over one this machine kept by its address before 2.6" in today


def test_a_disk_smaller_than_the_settings_ask_is_no_drift_where_no_repair_resizes_it(tmp_path) -> None:
    wanted = {"drift": {"cores": 4, "disk": "64G"}, "sized_tag": ""}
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
    log = tmp_path / "status.log"
    ran = _aw(made, home, tmp_path, "--json", "--only", "storage", env={"ANSIBLE_LOG_PATH": str(log)})
    report = _report(ran)
    asked = [request["path"] for request in _pve_requests(tmp_path / "fake")[sent:]]
    assert [path for path in asked if path.endswith(f"/qemu/{vmid}/config")]
    [storage] = [one for one in report["storages"] if one.get("storage") == "local-lvm"]
    assert storage["counted"] == status_pool.FLOOR
    assert size > 0 and storage["provisioned"] - storage["ours"] >= size, (size, storage)
    for text in (ran.stdout, ran.stderr, log.read_text() if log.exists() else ""):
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
