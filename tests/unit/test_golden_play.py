"""playbooks/golden.yml and golden_build.yml against the fake Proxmox (docs/architecture/lifecycle.md §4.14): which
template each new VM clones, the build VM made and never left, the golden made, and the old goldens deleted. What
reaches the build VM was the image scenario's (gone with K24): claude_vm_golden_image false skips it here, but for which
machine it reaches, held against a stand-in one (machine)."""

from __future__ import annotations

import json
import shutil
import sys

import pytest
import yaml
from harness import (
    PVE_SECRET,
    REPO,
    _executable,
    _failures,
    _fake_pve,
    _json_lines,
    _messages,
    _pve,
    _pve_requests,
    _pve_vars,
    _pve_vm,
    _results,
    _run,
)

from claude_vm import proxmox

GOLDEN = REPO / "playbooks" / "golden.yml"
BUILD = REPO / "playbooks" / "golden_build.yml"
PREFIX = "agent-warehouse-golden-"
BUILD_PREFIX = "agent-warehouse-build-"
# A play to run after both, which says what each new VM clones.
READ = [
    {
        "name": "Read what each VM clones",
        "hosts": "{{ groups['claude_vm_golden_pending'] | default([]) }}",
        "gather_facts": False,
        "tasks": [
            {"name": "Say the template", "ansible.builtin.debug": {"msg": "chose {{ claude_vm_golden_template }}"}}
        ],
    }
]


@pytest.fixture
def fake(tmp_path):
    yield from _fake_pve(tmp_path)


def _golden(tmp_path, fake, *names, on=True, then=(), env=None, pinned=None, **extra):
    """Run golden.yml and golden_build.yml, as just deploy does around its VMs, for the names against the fake, and then
    the plays given; the report. pinned: inventory vars of every host's beside the fake's."""
    root = tmp_path / "run"
    _pve_vars(root, fake, {"proxmox_template_golden": on, **(pinned or {})})
    playbook = root / "both.yml"
    playbook.write_text(
        yaml.safe_dump([{"ansible.builtin.import_playbook": str(each)} for each in (GOLDEN, BUILD)] + list(then))
    )
    args = {
        "vm_name": ",".join(names),
        "claude_vm_golden_image": False,
        "proxmox_template_build_agent_delay": 0.2,
        **extra,
    }
    report = _run(root, playbook, {}, "-e", json.dumps(args), timeout=240, env=env)
    assert report["rc"] == 0, (_failures(report), report["stderr"][-1500:])
    # A play whose group the run added no host to - golden templates off, nothing built - matches none unwarned.
    assert "Could not match supplied host pattern" not in report["stderr"], report["stderr"][-1500:]
    return report


def _vms(fake) -> list[dict]:
    return _pve(fake, "GET", "cluster/resources", type="vm")["data"]


def _config(fake, vmid) -> dict:
    return _pve(fake, "GET", f"nodes/pve/qemu/{vmid}/config")["data"]


def _choices(report) -> dict:
    return {
        host: result["ansible_facts"]["proxmox_template_golden_choice"]
        for name, host, result in _results(report)
        if name.endswith("golden_select | Choose the template") and "ansible_facts" in result
    }


def test_a_new_vm_with_none_of_its_key_gets_a_golden_built_and_no_build_vm_is_left(tmp_path, fake):
    report = _golden(tmp_path, fake, "alpha")
    (choice,) = _choices(report).values()
    assert choice["wanted"] and choice["golden"] == "" and choice["base"] == "9000"
    goldens = [vm for vm in _vms(fake) if vm.get("name", "").startswith(PREFIX)]
    assert [vm["name"] for vm in goldens] == [PREFIX + choice["key"][:12]]
    (made,) = goldens
    assert made["template"] == 1
    config = _config(fake, made["vmid"])
    # Nothing a clone would inherit and take as its own: no cloud-init user, no keys, no tag.
    assert not {"ciuser", "cipassword", "sshkeys", "tags", "nameserver", "searchdomain"} & set(config)
    record = proxmox.golden_read(config)
    assert record["key"] == choice["key"] and record["node"] == "pve" and record["disk"] == "12G"
    assert config["description"].count("\n") == 0 and proxmox._template_record(config) is None
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith(BUILD_PREFIX)]


def test_the_build_vm_never_carries_the_ownership_tag(tmp_path, fake):
    _golden(tmp_path, fake, "alpha")
    tagged = [
        call
        for call in _pve_requests(tmp_path)
        if call["method"] in ("PUT", "POST") and "tags" in call["params"] and call["path"].endswith("/config")
    ]
    assert tagged and all(call["params"]["tags"] == "agent-warehouse-build" for call in tagged), tagged
    started = [
        call for call in _pve_requests(tmp_path) if call["path"].endswith("/config") and "description" in call["params"]
    ]
    assert any(proxmox.build_read(call["params"]["description"]) for call in started)
    # No password hash enters the disk.
    assert not [call for call in _pve_requests(tmp_path) if "cipassword" in call["params"]]


def test_a_second_vm_of_the_key_clones_the_golden_and_nothing_is_built(tmp_path, fake):
    _golden(tmp_path, fake, "alpha")
    (made,) = [vm for vm in _vms(fake) if vm.get("name", "").startswith(PREFIX)]
    report = _golden(tmp_path, fake, "beta")
    (choice,) = _choices(report).values()
    assert choice["golden"] == str(made["vmid"]) and choice["golden_name"] == made["name"] and not choice["wanted"]
    assert len([vm for vm in _vms(fake) if vm.get("name", "").startswith(PREFIX)]) == 1
    assert _messages(report, "Say which golden template this VM clones") == {
        "beta": f"beta clones the golden template {made['name']}, with the toolchain already on it."
    }


def test_a_vm_that_exists_gets_none_and_nothing_is_built(tmp_path, fake):
    _pve_vm(fake, 9100, "alpha")
    report = _golden(tmp_path, fake, "alpha")
    assert _choices(report)["alpha"]["exists"] is True
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


def test_off_nothing_is_chosen_or_built(tmp_path, fake):
    report = _golden(tmp_path, fake, "alpha", on=False)
    assert _choices(report) == {}
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]
    # Only reads reach Proxmox: collection lists, and finds nothing to delete.
    assert {call["method"] for call in _pve_requests(tmp_path)} <= {"GET"}


def test_a_build_of_the_key_another_run_has_under_way_leaves_the_vm_on_the_base(tmp_path, fake):
    first = _golden(tmp_path / "first", fake, "alpha")
    key = next(iter(_choices(first).values()))["key"]
    # Put the golden aside, and a build VM of that key, started just now, in its place.
    for vm in _vms(fake):
        if vm.get("name", "").startswith(PREFIX):
            _pve(fake, "DELETE", f"nodes/pve/qemu/{vm['vmid']}")
    _pve(fake, "POST", "nodes/pve/qemu/9000/clone", newid=9200, name=BUILD_PREFIX + key[:12])
    _pve(
        fake,
        "PUT",
        "nodes/pve/qemu/9200/config",
        tags="agent-warehouse-build",
        description=proxmox.build_record({"key": key, "started": _now()}),
    )
    report = _golden(tmp_path / "second", fake, "alpha")
    assert any("Another run is building" in str(result.get("msg", "")) for _, _, result in _results(report))
    assert [vm["vmid"] for vm in _vms(fake) if vm.get("name", "").startswith(BUILD_PREFIX)] == [9200]
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith(PREFIX)]


def test_a_build_vm_a_run_cut_short_left_is_deleted_and_nothing_else(tmp_path, fake):
    _pve(fake, "POST", "nodes/pve/qemu/9000/clone", newid=9201, name=BUILD_PREFIX + "0" * 12)
    _pve(fake, "PUT", "nodes/pve/qemu/9201/config", tags="agent-warehouse-build", description="")
    # Named as one, but not tagged as one: someone's, never deleted.
    _pve(fake, "POST", "nodes/pve/qemu/9000/clone", newid=9202, name=BUILD_PREFIX + "1" * 12)
    _golden(tmp_path, fake, "alpha")
    ids = {vm["vmid"] for vm in _vms(fake)}
    assert 9201 not in ids and 9202 in ids


def test_a_build_of_another_key_another_run_has_under_way_is_left_alone(tmp_path, fake):
    other = "a" * 64
    _pve(fake, "POST", "nodes/pve/qemu/9000/clone", newid=9203, name=BUILD_PREFIX + other[:12])
    _pve(
        fake,
        "PUT",
        "nodes/pve/qemu/9203/config",
        tags="agent-warehouse-build",
        description=proxmox.build_record({"key": other, "started": _now()}),
    )
    report = _golden(tmp_path, fake, "alpha")
    assert 9203 in {vm["vmid"] for vm in _vms(fake)}
    (choice,) = _choices(report).values()
    # And this run still built its own.
    assert [vm["name"] for vm in _vms(fake) if vm.get("name", "").startswith(PREFIX)] == [PREFIX + choice["key"][:12]]


def test_a_vm_too_small_for_a_golden_clones_the_base_and_none_is_built(tmp_path, fake):
    report = _golden(tmp_path, fake, "alpha", vm_disk_size="8G")
    (choice,) = _choices(report).values()
    assert not choice["wanted"] and "smaller" in choice["said"]
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


def test_a_base_with_a_larger_disk_keeps_it_and_is_never_shrunk(tmp_path, fake):
    _pve(fake, "PUT", "nodes/pve/qemu/9000/config", scsi0="local-lvm:base-9000-disk-0,discard=on,size=40G")
    _golden(tmp_path, fake, "alpha", vm_disk_size="64G")
    (made,) = [vm for vm in _vms(fake) if vm.get("name", "").startswith(PREFIX)]
    assert proxmox.golden_read(_config(fake, made["vmid"]))["disk"] == "40G"
    assert not [call for call in _pve_requests(tmp_path) if call["path"].endswith("/resize")]


def test_a_vm_that_finds_no_golden_clones_the_base_and_the_golden_is_the_next_vm_s(tmp_path, fake):
    report = _golden(tmp_path, fake, "alpha", then=READ)
    (made,) = [vm for vm in _vms(fake) if vm.get("name", "").startswith(PREFIX)]
    assert _messages(report, "Say the template") == {"alpha": "chose "}
    next_one = _golden(tmp_path / "next", fake, "beta", then=READ)
    assert _messages(next_one, "Say the template") == {"beta": f"chose {made['vmid']}"}


def test_a_template_step_that_fails_deletes_the_renamed_vm_and_says_so(tmp_path, fake):
    # By then golden_template has renamed the VM and deleted its build tag.
    _pve(fake, "PUT", "fake/refuse", suffix="/template")
    report = _golden(tmp_path, fake, "alpha")
    assert any("could not be made" in str(result.get("msg", "")) for _, _, result in _results(report))
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


def test_a_build_that_fails_before_its_vm_is_tagged_deletes_it(tmp_path, fake):
    _pve(fake, "PUT", "fake/refuse", suffix="/config")
    report = _golden(tmp_path, fake, "alpha")
    assert any("could not be built" in str(result.get("msg", "")) for _, _, result in _results(report))
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


def test_a_build_vm_left_over_is_deleted_with_golden_templates_off(tmp_path, fake):
    _pve(fake, "POST", "nodes/pve/qemu/9000/clone", newid=9204, name=BUILD_PREFIX + "2" * 12)
    _pve(fake, "PUT", "nodes/pve/qemu/9204/config", tags="agent-warehouse-build", description="")
    _golden(tmp_path, fake, "alpha", on=False)
    assert 9204 not in {vm["vmid"] for vm in _vms(fake)}


def test_a_cleanup_that_cannot_read_the_vm_says_so_and_does_not_forget_it_silently(tmp_path, fake):
    _pve(fake, "PUT", "fake/refuse", suffix="/template")
    _pve(fake, "PUT", "fake/refuse", suffix="/config", methods="GET")
    report = _golden(tmp_path, fake, "alpha")
    said = [str(result.get("msg", "")) for _, _, result in _results(report)]
    assert any("was not deleted: its config could not be read" in each for each in said), said


def test_a_golden_already_gone_when_it_is_deleted_fails_nothing(tmp_path, fake):
    # proxmox_kvm says of a VM already gone only changed=false, with no msg to read.
    old = proxmox.golden_record(
        {"key": "e" * 64, "build": 1, "base": "x", "node": "pve", "built": "2020-01-01T00:00:00Z", "disk": "12G"}
    )
    _pve(fake, "POST", "nodes/pve/qemu/9000/clone", newid=9300, name=PREFIX + "e" * 12)
    _pve(fake, "PUT", "nodes/pve/qemu/9300/config", description=old)
    _pve(fake, "POST", "nodes/pve/qemu/9300/template")
    _pve(fake, "PUT", "fake/vanish", vmid=9300)
    _golden(tmp_path, fake, "alpha", on=False)


def test_a_node_with_no_room_for_the_build_vm_builds_none_and_says_so(tmp_path, fake):
    _pve(fake, "PUT", "fake/privileges", token="ansible", path="/nodes/pve", privs="Sys.Audit")
    report = _golden(tmp_path, fake, "alpha", proxmox_template_golden_memory_mb=99999999)
    said = [str(result.get("msg", "")) for _, _, result in _results(report)]
    assert any("GiB free" in each for each in said), said
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


def test_an_image_option_holding_a_vault_value_makes_no_golden_and_says_the_option_not_the_value(tmp_path, fake):
    report = _golden(tmp_path, fake, "alpha", common_extra_packages=[f"pkg-{PVE_SECRET}"], then=READ)
    assert _choices(report) == {}
    said = [str(result.get("msg", "")) for _, _, result in _results(report)]
    assert any("common.common_extra_packages holds a vault value" in each for each in said), said
    assert not any(PVE_SECRET in each for each in said)
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


def test_only_provisioning_says_a_vm_was_cloned_from_a_golden():
    # Configure refuses a golden clone whose options differ. A set_fact of the name it reads would outrank
    # provisioning's add_host, and hold VMs that never touched a golden to that.
    written = [
        path.relative_to(REPO).as_posix()
        for path in [*(REPO / "playbooks").rglob("*.yml"), *(REPO / "roles").rglob("*.yml")]
        if "claude_vm_golden_cloned:" in path.read_text()
    ]
    assert written == ["playbooks/provision.yml"]


def test_goldens_past_the_collection_age_are_deleted_but_never_the_base_or_a_vm(tmp_path, fake):
    old = proxmox.golden_record(
        {"key": "e" * 64, "build": 1, "base": "x", "node": "pve", "built": "2020-01-01T00:00:00Z", "disk": "12G"}
    )
    _pve(fake, "POST", "nodes/pve/qemu/9000/clone", newid=9300, name=PREFIX + "e" * 12)
    _pve(fake, "PUT", "nodes/pve/qemu/9300/config", description=old)
    _pve(fake, "POST", "nodes/pve/qemu/9300/template")
    # A VM named as a golden, not a template, with no golden's record: no golden, never deleted.
    _pve(fake, "POST", "nodes/pve/qemu/9000/clone", newid=9301, name=PREFIX + "f" * 12)
    _pve(fake, "PUT", "nodes/pve/qemu/9301/config", description="mine")
    _golden(tmp_path, fake, "alpha", on=False)
    ids = {vm["vmid"] for vm in _vms(fake)}
    assert 9300 not in ids and {9000, 9301} <= ids


def test_a_build_vm_whose_options_an_extra_var_outranks_is_refused_and_deleted(tmp_path, fake):
    # Its key in a file of the build's own: a host var or -e of the same name would reach it on the user's own file.
    report = _golden(tmp_path, fake, "alpha", ansible_ssh_common_args="-o ProxyJump=jump.invalid")
    said = [
        str(result.get("msg", ""))
        for _, _, result in _results(report)
        if "could not be built" in str(result.get("msg"))
    ]
    assert said and "outranks the build VM's own" in said[0], said
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


def test_the_build_vm_gets_the_common_args_configured_after_its_own():
    (play,) = [play for play in yaml.safe_load(BUILD.read_text()) if "Add the build VM as a host" in json.dumps(play)]
    (added,) = [
        task["ansible.builtin.add_host"]
        for block in play["tasks"]
        for task in block.get("block", [block])
        if task.get("name") == "Add the build VM as a host"
    ]
    common = " ".join(added["ansible_ssh_common_args"].split())
    assert common.endswith(
        "{{ ansible_ssh_common_args | default(lookup('ansible.builtin.config', 'ssh_common_args',"
        " plugin_type='connection', plugin_name='ssh')) }}"
    ), common


def test_a_build_that_fails_leaves_the_vms_on_the_base_and_deletes_what_it_made(tmp_path, fake):
    # An agent that never answers: the build VM never reports an address.
    report = _golden(tmp_path, fake, "alpha", proxmox_template_build_agent_retries=1)
    assert any("could not be built" in str(result.get("msg", "")) for _, _, result in _results(report))
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


def _added(report) -> dict:
    """What the build VM was published with: the add_host's host variables."""
    (added,) = [
        result["add_host"]["host_vars"]
        for name, _, result in _results(report)
        if name == "Add the build VM as a host" and "add_host" in result
    ]
    return added


def test_the_build_reads_the_route_direct_where_the_run_settled_it_so(tmp_path, fake):
    # The run's own route, settled by its import of tasks/vm_route.yml: direct (the harness's pin), so no hop, no
    # words of one, and no socket of its own, which Ansible reads as its own default.
    added = _added(_golden(tmp_path, fake, "alpha"))
    assert "ProxyCommand" not in added["ansible_ssh_common_args"] and added["claude_vm_ssh_via"] == ""
    assert added["ansible_control_path"] == ""


@pytest.fixture
def hop(tmp_path):
    """A route through a stand-in hop (test_route.py's): (its directory, the hop's settings)."""
    import shutil
    import tempfile

    from test_route import STAND_IN

    from claude_vm import route

    folder = tmp_path / "hop"
    folder.mkdir()
    (folder / "ssh").write_text(STAND_IN)
    (folder / "ssh").chmod(0o755)
    (folder / "mode").write_text("open")
    (folder / "forward").write_text("answer")
    control = tempfile.mkdtemp(prefix="aw-", dir="/tmp")
    yield folder, route.hop_settings(ssh=str(folder / "ssh"), user="root", host="100.64.0.7", control_dir=control)
    shutil.rmtree(control, ignore_errors=True)


def _through(settled: dict, login: str, forward: str) -> dict:
    return {
        "claude_vm_route": {
            "route": "host",
            "setting": "host",
            "hop": settled,
            "policy": "accept-new",
            "said": True,
            "login": login,
            "forward": forward,
            "jumps": [],
        }
    }


def test_a_build_vm_through_the_host_is_published_with_the_hop_and_held_to_it(tmp_path, fake, hop):
    # The run's VMs each brought a jump of their own, so no forward was made: the build VM's is.
    folder, settled = hop
    report = _golden(tmp_path, fake, "alpha", **_through(settled, "held", ""))
    added = _added(report)
    from claude_vm import route

    address = added["ansible_host"]
    assert route.ssh_proxies(added["ansible_ssh_common_args"]) == [
        ("ProxyCommand", " ".join(route.hop_argv(settled, address, "accept-new")))
    ]
    assert added["claude_vm_ssh_via"] == "-J root@100.64.0.7"
    assert added["ansible_control_path"].startswith("%(directory)s/aw-")
    calls = (folder / "calls").read_text()
    assert f"-W {address}:22" in calls and " -O check " in calls


@pytest.mark.parametrize(("login", "forward"), [("failed", ""), ("held", "failed")])
def test_a_build_vm_through_a_host_this_run_could_not_use_is_never_cloned(tmp_path, fake, hop, login, forward):
    # The aliases went on past a login or a forward that failed: what the run knows before the clone, it refuses
    # before the clone - no build VM made, started or deleted, and nothing reaches the hop.
    folder, settled = hop
    report = _golden(tmp_path, fake, "alpha", **_through(settled, login, forward))
    said = [
        str(result.get("msg", ""))
        for _, _, result in _results(report)
        if "could not be built" in str(result.get("msg"))
    ]
    assert said and "which this run found could not be used as the hop (said above), so none was cloned" in said[0]
    assert not [
        name for name, _, result in _results(report) if name == "Add the build VM as a host" and "add_host" in result
    ]
    assert not (folder / "calls").exists()
    changes = [f"{one['method']} {one['path']}" for one in _pve_requests(tmp_path) if one["method"] != "GET"]
    assert not [change for change in changes if change.endswith(("/clone", "/status/start", "/status/stop"))], changes
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


# The ssh to the machine at the build VM's address. It runs nothing: each module sent to it is recorded and answered as
# done, so the scrub itself may arrive. Which machine answers, each time its UUID is read or a command of the scrub is
# held to one, is the next word of "answers", the last one staying: "build" is the build VM, as the fake Proxmox made
# it, anything else the UUID given, and "unreadable" a machine that shows none.
MACHINE = f"""#!{sys.executable}
import json, re, sys
from pathlib import Path

here = Path(__file__).parent
words = sys.argv[-1]
if "python3" not in words:
    # A module's temporary directory, which copy asks for ahead of time: named, and never made.
    print("".join(f"{{name}}=/nowhere/{{name}}" for name in re.findall(r"(ansible-tmp-[\\d.-]+)=", words)[:1]))
    sys.exit(0)
# Become's word first: Ansible sends the module only once it has seen it.
print("".join(re.findall("BECOME-SUCCESS-[a-z]+", words)[:1]), flush=True)
sent = sys.stdin.read()
module = re.search(r"module_fqn='ansible\\.modules\\.(\\w+)'", sent).group(1)
read = "cat /sys/class/dmi/id/product_uuid" in sent
held = re.search("GOLDEN_UUID=([0-9A-Fa-f-]*)", words) if "exit 75" in sent else None
with (here / "ran").open("a") as ran:
    ran.write(json.dumps("the UUID read" if read else f"held to {{held.group(1)}}" if held else module) + "\\n")
answer = {{"changed": True, "rc": 0, "stdout": "", "stderr": "", "files": [], "ping": "pong"}}
answer["stat"] = {{"exists": True, "isdir": False}}
if module == "getent":
    answer["ansible_facts"] = {{"getent_passwd": {{"dev": ["x", "1000", "1000", "", "/home/dev", "/bin/bash"]}}}}
if module == "setup":
    answer["ansible_facts"] = {{"architecture": "x86_64", "virtualization_type": "kvm"}}
if read or held:
    answers = (here / "answers").read_text().split()
    (here / "answers").write_text(" ".join(answers[1:] or answers))
    who = answers[0]
    if who == "build":
        vms = json.loads((here.parent / "pve" / "state.json").read_text()).values()
        (who,) = [vm["config"]["smbios1"][5:] for vm in vms if vm["name"].startswith("{BUILD_PREFIX}")]
    if held and who != held.group(1):
        answer.update(rc=75, failed=True, msg="non-zero return code")
    answer.update({{"rc": 1, "stderr": "No such file"}} if who == "unreadable" else {{"stdout": who}})
print(json.dumps(answer))
"""
ANOTHER = "0b5f5bbc-4a1f-4c1e-9d6b-6f1c2d3e4f50"


@pytest.fixture
def machine(tmp_path):
    """What reaches the build VM reaches the stand-in (MACHINE) instead: a function of what it answers, which returns
    the variables and the environment of a run. The roles' image entry points are emptied to a command each."""
    folder = tmp_path / "machine"
    roles = folder / "roles"
    for role in ("common", "dev_tools", "claude_code"):
        shutil.copytree(REPO / "roles" / role, roles / role, ignore=shutil.ignore_patterns("molecule"))
        step = {"name": "Put the image on it", "ansible.builtin.command": {"cmd": f"image {role}"}}
        (roles / role / "tasks" / "image.yml").write_text(yaml.safe_dump([step]))
    _executable(folder / "ssh", MACHINE)

    def answering(*answers: str) -> dict:
        (folder / "answers").write_text(" ".join(answers))
        return {
            "ansible_ssh_executable": str(folder / "ssh"),
            "ansible_control_path_dir": str(folder / "cp"),
            "claude_vm_golden_image": True,
            "env": {"ANSIBLE_PIPELINING": "1", "ANSIBLE_ROLES_PATH": f"{roles}:{REPO / 'roles'}"},
        }

    return answering


def _machine_ran(tmp_path) -> list[str]:
    """Each module the machine at the build VM's address was sent, in order, after the first ping."""
    return _json_lines(tmp_path / "machine" / "ran")[1:]


def _not_the_build_vm(tmp_path, fake, report) -> None:
    said = list(_messages(report, "Say the image could not be built").values())
    assert len(said) == 1 and "The machine at the build VM's address is not the build VM" in said[0], said
    assert "so the image stops there" in said[0] and _added(report)["ansible_host"] not in said[0], said
    # The build VM went as any failed build's does, and no golden was made of it.
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith((PREFIX, BUILD_PREFIX))]


@pytest.mark.parametrize("answer", [ANOTHER, "unreadable"])
def test_a_machine_that_is_not_the_build_vm_is_only_read_and_the_build_vm_is_deleted(tmp_path, fake, machine, answer):
    # A running VM of the person's with the address the build VM reports: the image and the scrub were its end.
    report = _golden(tmp_path, fake, "alpha", **machine(answer))
    assert _machine_ran(tmp_path) == ["the UUID read"]
    _not_the_build_vm(tmp_path, fake, report)


@pytest.mark.parametrize("deleting", [False, True])
def test_a_machine_that_is_another_by_the_scrub_keeps_everything(tmp_path, fake, machine, deleting):
    # A connection made again while the image was put on, or between the check and the deletion: two VMs of one
    # template may share an address and a host key.
    report = _golden(tmp_path, fake, "alpha", **machine("build", *["build"] * deleting, ANOTHER))
    ran = _machine_ran(tmp_path)
    assert ran.count("the UUID read") == 2, ran
    assert ran[-1].startswith("held to ") if deleting else ran[-1] == "the UUID read", ran
    assert len([each for each in ran if each.startswith("held to ")]) == deleting, ran
    _not_the_build_vm(tmp_path, fake, report)


def test_the_build_vm_itself_is_set_up_scrubbed_and_made_a_golden(tmp_path, fake, machine):
    _golden(tmp_path, fake, "alpha", **machine("build"))
    ran = _machine_ran(tmp_path)
    (made,) = [vm for vm in _vms(fake) if vm.get("name", "").startswith(PREFIX)]
    held = "held to " + proxmox.smbios_uuid(_config(fake, made["vmid"]))
    # Read before anything else, and again straight before the first command that deletes, which holds itself to it.
    assert ran[0] == "the UUID read" and ran[ran.index(held) - 1] == "the UUID read", ran
    assert ran.count(held) == 5 and ran[-1] == held, ran
    assert not [vm for vm in _vms(fake) if vm.get("name", "").startswith(BUILD_PREFIX)]


# Review 325's M1: a variable of the scrub's own name set where the host's vars show it, naming the machine at the
# build VM's address, which is another: the build reads only the UUID it recorded, and the shared tasks' one name is
# refused from anywhere but the play's import.
@pytest.mark.parametrize(
    ("where", "name"),
    [
        ("inventory", "claude_vm_golden_build_uuid"),
        ("extra", "claude_vm_golden_build_uuid"),
        ("inventory", "claude_vm_golden_held_to"),
        ("extra", "claude_vm_golden_held_to"),
    ],
)
def test_no_variable_of_the_person_s_says_which_machine_the_build_scrubs(tmp_path, fake, machine, where, name):
    pinned = {name: ANOTHER} if where == "inventory" else None
    extra = {name: ANOTHER} if where == "extra" else {}
    report = _golden(tmp_path, fake, "alpha", pinned=pinned, **machine(ANOTHER), **extra)
    assert _machine_ran(tmp_path) == ["the UUID read"]
    _not_the_build_vm(tmp_path, fake, report)


@pytest.mark.parametrize(
    ("recorded", "answer", "held"),
    [
        (ANOTHER, ANOTHER.upper(), True),
        (ANOTHER.upper(), ANOTHER, True),
        ("", "unreadable", False),
        ("", ANOTHER, False),
    ],
)
def test_the_uuids_are_compared_without_case_and_none_is_never_equal(tmp_path, machine, recorded, answer, held):
    given = machine(answer)
    root = tmp_path / "run"
    root.mkdir()
    vm = {"ansible_host": "192.0.2.10", "ansible_python_interpreter": "/usr/bin/python3"}
    vm |= {name: given[name] for name in ("ansible_ssh_executable", "ansible_control_path_dir")}
    record = {"ansible.builtin.set_fact": {"proxmox_template_build_vm": {"uuid": recorded}}}
    check = {
        "ansible.builtin.import_tasks": str(REPO / "playbooks" / "tasks" / "golden_identity.yml"),
        "vars": {"claude_vm_golden_held_to": "{{ hostvars['localhost'].proxmox_template_build_vm.uuid }}"},
    }
    playbook = root / "identity.yml"
    playbook.write_text(
        yaml.safe_dump(
            [
                {"hosts": "localhost", "gather_facts": False, "tasks": [record]},
                {"hosts": "vm", "gather_facts": False, "become": True, "tasks": [check]},
            ]
        )
    )
    report = _run(root, playbook, {"vm": vm}, timeout=60, env=given["env"])
    assert (report["rc"] == 0) is held, _failures(report)
    assert held or "is not the build VM" in str(_failures(report)), _failures(report)


# The new engine's generalise play, run as layer 1 runs it, against the stand-in (review 325's M2): its shared tasks are
# golden_build.yml's, and what it is given must reach their check.
GENERALIZE = REPO / "playbooks" / "generalize.yml"
BUILT = "5c0ffee0-1234-4abc-8def-0123456789ab"


def _generalize(tmp_path, machine, uuid, *answers, inventory=None, extra=None) -> tuple[dict, list[str]]:
    """playbooks/generalize.yml with its variables as layer 1 gives them, -e @file, the UUID uuid, against the stand-in
    answering answers; the report, and each module the machine was sent. inventory: the host's own vars beside; extra:
    another -e."""
    given = machine(*answers)
    root = tmp_path / "run"
    root.mkdir()
    vm = {"ansible_host": "192.0.2.10", "ansible_python_interpreter": "/usr/bin/python3", **(inventory or {})}
    vm |= {name: given[name] for name in ("ansible_ssh_executable", "ansible_control_path_dir")}
    variables = root / "generalize.json"
    variables.write_text(json.dumps({"vm_user": "dev", "claude_vm_golden_build_uuid": uuid}))
    more = ("-e", json.dumps(extra)) if extra else ()
    report = _run(root, GENERALIZE, {"vm": vm}, "-e", f"@{variables}", *more, timeout=120, env=given["env"])
    return report, _json_lines(tmp_path / "machine" / "ran")


def _held(ran: list[str]) -> list[str]:
    return [each for each in ran if each.startswith("held to ")]


def test_the_generalise_play_holds_the_machine_to_the_uuid_it_is_given(tmp_path, machine):
    report, ran = _generalize(tmp_path, machine, BUILT, BUILT)
    assert report["rc"] == 0, _failures(report)
    # Read once, straight before the first deletion; then each command that cannot be undone holds itself to it.
    assert ran.count("the UUID read") == 1 and ran[ran.index("the UUID read") + 1] == f"held to {BUILT}", ran
    assert _held(ran) == [f"held to {BUILT}"] * 5 and ran[-1] == f"held to {BUILT}", ran


@pytest.mark.parametrize(
    ("uuid", "answer"),
    [("", BUILT), ("", "unreadable"), (ANOTHER, BUILT), (BUILT, ANOTHER), (BUILT, "unreadable")],
    ids=["no uuid", "no uuid and none shown", "another uuid given", "another machine", "unreadable"],
)
def test_the_generalise_play_deletes_nothing_on_a_machine_not_shown_to_be_the_one(tmp_path, machine, uuid, answer):
    report, ran = _generalize(tmp_path, machine, uuid, answer)
    assert report["rc"] != 0 and "is not the build VM" in str(_failures(report)), _failures(report)
    assert "the UUID read" in ran and _held(ran) == [], ran


def test_the_generalise_play_s_first_deletion_refuses_a_machine_swapped_in_after_the_check(tmp_path, machine):
    report, ran = _generalize(tmp_path, machine, BUILT, BUILT, ANOTHER)
    assert report["rc"] != 0, _failures(report)
    assert ran.count("the UUID read") == 1 and _held(ran) == [f"held to {BUILT}"] and ran[-1] == _held(ran)[0], ran


def test_a_container_switch_given_as_false_is_a_vm_s_scrub(tmp_path, machine):
    report, ran = _generalize(tmp_path, machine, BUILT, BUILT, extra={"claude_vm_golden_container": False})
    assert report["rc"] == 0, _failures(report)
    assert ran.count("the UUID read") == 1 and _held(ran) == [f"held to {BUILT}"] * 5, ran


@pytest.mark.parametrize(
    ("inventory", "extra", "answer", "done"),
    [
        ({"claude_vm_golden_build_uuid": ANOTHER}, None, BUILT, True),
        ({"claude_vm_golden_build_uuid": ANOTHER}, None, ANOTHER, False),
        ({"claude_vm_golden_held_to": ANOTHER}, None, ANOTHER, False),
        (None, {"claude_vm_golden_held_to": ANOTHER}, ANOTHER, False),
    ],
    ids=["a host var beside the build", "a host var naming the machine", "the shared name as a host var", "as -e"],
)
def test_no_variable_but_the_play_s_own_says_which_machine_is_scrubbed(
    tmp_path, machine, inventory, extra, answer, done
):
    report, ran = _generalize(tmp_path, machine, BUILT, answer, inventory=inventory, extra=extra)
    assert (report["rc"] == 0) is done, _failures(report)
    assert _held(ran) == ([f"held to {BUILT}"] * 5 if done else []), ran


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
