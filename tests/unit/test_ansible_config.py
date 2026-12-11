"""What ansible.cfg makes of the connections and inventories a run from the checkout reads: a developer's run of the
layer-1 play, the syntax check, ansible-lint and the guest roles' scenarios.

Pipelining is on for the modules run on this machine as for those on the VMs. Set only for ssh, it left each module the
controller runs written into ~/.ansible/tmp as a file before it ran, and left there by a run killed part way.

Only the inventory plugins a run here needs are enabled: never script, which runs any executable file in the inventory
folder, nor auto, which loads any inventory plugin a YAML file there names. A YAML inventory beside an executable file
parses and the file never runs; the Vagrantfile's own inventory, JSON with the one host and no group, parses to its
four variables; and an INI inventory of a user's own, with a group, parses.

Its keys are the cutover's list (card K27), and no other: what pointed at what K24 to K27 deleted (the inventory, the
2.x stdout callback and its folder, the modules' and actions' folders) and ssh_args, whose one source is the layer-1
child's generated configuration, stay gone.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from harness import _env

REPO = Path(__file__).resolve().parents[2]
INVENTORY = Path(sys.executable).with_name("ansible-inventory")
# What the Vagrantfile writes for its provisioner (its INVENTORY): JSON, the engine's form, one host and no group.
VAGRANT_HOST = {
    "ansible_host": "127.0.0.1",
    "ansible_port": 2222,
    "ansible_user": "vagrant",
    "ansible_ssh_private_key_file": "/k",
}
# An inventory of a user's own in INI, with a group, as Vagrant's provisioner wrote one before the Vagrantfile's own.
INI_INVENTORY = """default ansible_host=127.0.0.1 ansible_port=2222 ansible_user='vagrant'

[claude_vms]
default
"""


def _config() -> configparser.ConfigParser:
    config = configparser.ConfigParser(interpolation=None)
    config.read(REPO / "ansible.cfg")
    return config


def test_modules_run_on_this_machine_are_pipelined_as_those_on_the_vms(tmp_path: Path) -> None:
    probe = (
        "from ansible.plugins.loader import connection_loader, init_plugin_loader\n"
        "from ansible.playbook.play_context import PlayContext\n"
        "init_plugin_loader([])\n"
        "for name in ('local', 'ssh'):\n"
        "    connection = connection_loader.get(name, PlayContext(), None)\n"
        "    connection.set_options(var_options={})\n"
        "    print(name, connection.get_option('pipelining'))\n"
    )
    # Run from the checkout, as every recipe is, so Ansible reads the checkout's own config; nothing of this
    # machine's Ansible settings, and a HOME of its own for the folders Ansible makes.
    env = {name: value for name, value in os.environ.items() if not name.startswith("ANSIBLE_")}
    env["HOME"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, "-c", probe], cwd=REPO, env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split("\n")[:2] == ["local True", "ssh True"], result.stdout


# Each section's keys, as card K27 rewrote the file.
KEYS = {
    "defaults": {
        "roles_path",
        "filter_plugins",
        "interpreter_python",
        "retry_files_enabled",
        "callback_result_format",
        "callbacks_enabled",
        "inject_facts_as_vars",
        "forks",
    },
    "inventory": {"enable_plugins"},
    "connection": {"pipelining"},
}


def test_the_file_holds_the_cutover_s_keys_and_no_other() -> None:
    config = _config()
    assert {section: set(config[section]) for section in config.sections()} == KEYS
    assert config.get("defaults", "inject_facts_as_vars") == "false"
    assert config.get("connection", "pipelining") == "true"


def test_no_inventory_plugin_runs_or_loads_code() -> None:
    enabled = {name.strip() for name in _config().get("inventory", "enable_plugins").split(",")}
    assert enabled == {"yaml", "ini"}


def _hosts(tmp_path: Path, source: Path) -> dict:
    enabled = _config().get("inventory", "enable_plugins")
    result = subprocess.run(
        [str(INVENTORY), "-i", str(source), "--list"],
        env=_env(tmp_path, f"[inventory]\nenable_plugins = {enabled}\n", HOME=str(tmp_path / "home")),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_an_inventory_parses_beside_an_executable_that_never_runs_and_the_vagrantfile_s_and_an_ini_one_parse(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "inventory"
    folder.mkdir()
    (folder / "hosts.yml").write_text("all:\n  children:\n    proxmox:\n      hosts:\n        pve: {}\n")
    ran = tmp_path / "ran"
    script = folder / "listing"
    script.write_text(f'#!/bin/sh\ntouch "{ran}"\necho "{{}}"\n')
    script.chmod(0o755)
    listed = _hosts(tmp_path, folder)
    assert listed["proxmox"]["hosts"] == ["pve"]
    assert not ran.exists(), "an executable file in the inventory folder was run"
    vagrantfile = (REPO / "Vagrantfile").read_text()
    assert '"all" => { "hosts" => { "default" => {' in vagrantfile
    assert re.findall(r'"(ansible_\w+)" =>', vagrantfile) == list(VAGRANT_HOST)
    vagrant = tmp_path / "system-inventory.json"
    vagrant.write_text(json.dumps({"all": {"hosts": {"default": VAGRANT_HOST}}}))
    listed = _hosts(tmp_path, vagrant)
    hostvars = listed["_meta"]["hostvars"]
    assert list(hostvars) == ["default"] and {name: hostvars["default"][name] for name in VAGRANT_HOST} == VAGRANT_HOST
    assert listed["ungrouped"]["hosts"] == ["default"] and listed["all"]["children"] == ["ungrouped"]
    ini = tmp_path / "users_inventory"
    ini.write_text(INI_INVENTORY)
    assert _hosts(tmp_path, ini)["claude_vms"]["hosts"] == ["default"]
