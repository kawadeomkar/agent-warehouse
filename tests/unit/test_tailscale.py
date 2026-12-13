"""The tailscale role's part of layer 1, its system entry (the package alone, where Tailscale is the VPN), and the
guards that keep every test off Tailscale. Joining, settings and reports are layer 2's step vpn-join
(tests/unit/test_aw_tailscale.py); the role's scenario runs the entry on a real VM.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from harness import GUARDED_TOOLS, JUST, _env, _every_task, _scenario_vars

REPO = Path(__file__).resolve().parents[2]
ROLE = REPO / "roles" / "tailscale"


def _role_tasks() -> dict:
    return {
        path.name: list(_every_task(yaml.safe_load(path.read_text())))
        for path in sorted((ROLE / "tasks").glob("*.yml"))
    }


def test_tailscale_is_called_by_name_so_a_stand_in_ahead_on_path_wins():
    text = "\n".join(path.read_text() for path in (ROLE / "tasks").glob("*.yml"))
    assert "/usr/bin/tailscale" not in text and "/usr/sbin/tailscale " not in text


def test_the_log_switch_is_a_drop_in_written_before_the_package():
    tasks = _role_tasks()["install.yml"]
    names = [task["name"] for task in tasks]
    drop_in = names.index("install | Keep tailscaled from uploading its logs, from its first start")
    package = names.index("install | Install Tailscale")
    assert drop_in < package
    # /etc/default/tailscaled is the package's conffile: created before it, dpkg
    # would keep it without PORT. Touched once, after the package, and only FLAGS.
    touching = [task["name"] for task in tasks if "/etc/default/tailscaled" in json.dumps(task)]
    assert touching == ["install | Hand tailscaled its extra flags"], touching
    assert names.index("install | Hand tailscaled its extra flags") > package


def test_the_role_has_no_handlers():
    # A handler runs at the system play's end, out of the reach of the entry that notified it.
    assert not (ROLE / "handlers").exists()
    for name, tasks in _role_tasks().items():
        assert not any("notify" in task for task in tasks), name


def test_ownership_asks_dpkg_rather_than_package_facts():
    # package_facts needs python3-apt, which this machine - where these tests run the role's files - lacks.
    text = "\n".join(path.read_text() for path in (ROLE / "tasks").glob("*.yml"))
    assert "package_facts" not in text.replace("# dpkg-query rather than package_facts", "").replace(
        "package_facts needs", ""
    )
    assert "dpkg-query" in (ROLE / "tasks" / "ownership.yml").read_text()


# ------------------------------------------- every test setup kept off Tailscale ---
def _runs_the_role(scenario: Path) -> bool:
    return any(
        re.search(r"configure\.yml|role: tailscale|name: tailscale", path.read_text())
        for path in scenario.glob("*.yml")
        if path.name != "molecule.yml"
    )


@pytest.mark.parametrize("scenario", sorted((REPO / "molecule").glob("*/")), ids=lambda path: path.name)
def test_every_playbook_scenario_that_runs_the_role_keeps_tailscale_off_the_network(scenario):
    # As login_desktop's guard reads it: a VM listed among the platforms has its
    # host_vars on top of group_vars/all, and a container prepare.yml can put
    # the stand-in on.
    if not _runs_the_role(scenario):
        return
    molecule = yaml.safe_load((scenario / "molecule.yml").read_text())
    platforms = [p["name"] for p in molecule.get("platforms", []) if "claude_vms" in p.get("groups", [])]
    group_all = _scenario_vars(sorted([*scenario.glob("group_vars/all/*.yml"), *scenario.glob("group_vars/all.yml")]))
    for host in platforms:
        found = {**group_all, **_scenario_vars(sorted(scenario.glob(f"host_vars/{host}.yml")))}
        assert found.get("tailscale_upload_logs") is False, (scenario.name, host)
    if platforms:
        prepare = (scenario / "prepare.yml").read_text()
        # The image scenario prepares its container as the configure scenario does, by importing that play.
        if "../configure/prepare.yml" in prepare:
            prepare = (scenario.parent / "configure" / "prepare.yml").read_text()
        assert "fake_tailscale.sh" in prepare and "dest: /usr/local/bin/tailscale" in prepare, scenario.name


def test_the_role_scenario_keeps_tailscale_off_the_network():
    scenario = ROLE / "molecule" / "default"
    for name in ("converge.yml", "side_effect.yml"):
        plays = yaml.safe_load((scenario / name).read_text())
        runs = [
            {**play.get("vars", {}), **task.get("vars", {})}
            for play in plays
            for task in _every_task(play.get("tasks", []))
            if "include_role" in str(task)
        ]
        assert runs, name
        for given in runs:
            assert given.get("tailscale_upload_logs") is False or not given.get("tailscale_wanted"), (name, given)
    prepare = (scenario / "prepare.yml").read_text()
    assert "fake_tailscale.sh" in prepare and "dest: /usr/local/bin/tailscale" in prepare


def test_the_vagrantfile_keeps_tailscale_off_the_network():
    # Vagrant loads no group_vars, so the role's own defaults - logs on - would apply.
    text = (REPO / "Vagrantfile").read_text()
    assert re.search(r"^\s*tailscale_upload_logs: false,", text, flags=re.M)
    assert "tailscale_auth_key" not in text


def test_every_role_scenario_is_in_the_justfile_and_ci():
    # Both lists are written by hand: a role left out of them is never tested.
    with_scenarios = {path.parent.parent.name for path in (REPO / "roles").glob("*/molecule/default")}
    evaluated = subprocess.run(
        [JUST, "--evaluate", "scenario_roles"], cwd=REPO, capture_output=True, text=True, check=True
    )
    roles = set(evaluated.stdout.split())
    ci = yaml.safe_load((REPO / ".github" / "workflows" / "ci.yml").read_text())
    matrix = set(ci["jobs"]["molecule"]["strategy"]["matrix"]["role"])
    assert with_scenarios == roles == matrix, (with_scenarios, roles, matrix)


def test_a_harness_run_finds_a_stand_in_tailscale_never_this_machine_s(tmp_path):
    # This Mac may have the real CLI on the PATH a run inherits. A run's own
    # PATH resolves tailscale to the failing stand-in, and a host's bin/ to the fake.
    path = _env(tmp_path)["PATH"]
    assert "tailscale" in GUARDED_TOOLS
    assert shutil.which("tailscale", path=path) == str(tmp_path / ".desktop" / "tailscale")


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("alpha", "alpha"),
        ("Alpha.Lab", "alpha-lab"),
        ("my_vm", "my-vm"),
        ("x..y", "x-y"),
        ("--a--", "a"),
        ("a" * 70, "a" * 63),
        # Cut to 63, then no "-" left at its end.
        ("a" * 62 + "-b", "a" * 62),
    ],
)
def test_a_vm_s_name_is_made_one_dns_label(name, label):
    from claude_vm.status import inputs as settings
    from claude_vm.vpn.tailscale import tailscale_label

    assert tailscale_label(name) == label == settings.dns_label(name)


@pytest.mark.parametrize(
    ("others", "hostname", "name", "labels"),
    [
        # The default: each other VM's own label.
        (["web-2", "DB"], "web", "web", ["db", "web-2"]),
        # A machine name of the user's own, with this VM's label inside it: the same around each other's.
        (["web-2"], "dev-web", "web", ["dev-web-2"]),
        (["web-2"], "web-lab", "web", ["web-2-lab"]),
        (["Web.2"], "Dev-Web", "web", ["dev-web-2"]),
        # This VM's label in two places: either may be where the name went.
        (["y"], "x-lab-x", "x", ["x-lab-y", "y-lab-x"]),
        # Two VMs' names that make one machine name: this VM's own is among the others'.
        (["alpha.lab"], "alpha-lab", "alpha-lab", ["alpha-lab"]),
        # A machine name with no label of the VM's name in it, one for every VM: nothing tells them apart.
        (["db"], "devbox", "web", ["devbox"]),
        (["db"], "devbox", "--", ["devbox"]),
        # No other VM: nothing to compare.
        ([], "devbox", "web", []),
        (["--"], "devbox", "web", []),
    ],
)
def test_the_other_vms_machine_names_are_made_as_this_vm_s(others, hostname, name, labels):
    from claude_vm.vpn.tailscale import tailscale_sibling_labels

    assert tailscale_sibling_labels(others, hostname, name) == labels


def test_the_other_vms_names_are_a_list():
    from claude_vm.vpn.tailscale import tailscale_sibling_labels

    with pytest.raises(ValueError, match="as a list"):
        tailscale_sibling_labels("web-2", "web", "web")
