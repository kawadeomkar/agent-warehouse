"""aw status's settings, worked out from the fleet's files in the command's own process
(lib/claude_vm/cli/status_inputs.py; docs/architecture/engine.md §16.3).

The settings half of tests/unit/test_status_settings.py, which stays as it is. For E4's fleet folder as init makes it
(tests/unit/fleet_fixture.py) beside the example files filled in as init fills them, and for the same fleet with a
setting of each file's and each secret set, `load` gives what today's status/settings.py's `load` gives for the
inventory that says the same, path for path, but for the differences `_differences` names, each checked to be what it
says, with why. Today's is asked in a Python of its own, as today's status asks it. A value given for one run with --set
outranks every file; a secret's row, a name that is no setting's, a value of the wrong type and a value that is one of
the vault's secrets are each refused, the word given never said back, the first three before any file is read. The
person's own ssh options reach ssh each pair one word, held to the SSH runner's rule for every other verb. `load`
sends nothing, starts no ssh (a refusing one is first on PATH) and keeps nothing. What aw status imports is held by
tests/unit/test_aw_cli_imports.py alone. The lines a VM's report says are aw's, each the printer's whole line, where
today's are just's (each such difference below), and `load` gives under "pool" what aw status's reader of the fleet
reads by (lib/claude_vm/cli/status_pool.py, tests/unit/test_aw_status_pool.py), which today's has no key of.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fleet_fixture import HOST, Template, refusing_ssh, whole_fleet
from harness import ENGINE_POOL, ENGINE_TOKEN, ENGINE_USER, REPO, _env, fake_fleet
from pki import proxmox_pki
from test_aw_transport import _Tunnel

from claude_vm import route
from claude_vm.cli import status_inputs
from claude_vm.fleet import overrides, paths, registry, sealed, vaultkey
from claude_vm.secret import Secret
from claude_vm.status import engine, found
from claude_vm.status import settings as todays

# The project's ansible.cfg's settings that today's status reads: how many machines a run reaches at once, and ssh's
# own options, which status's are made of.
CFG = (
    "forks = 20\n"
    "[ssh_connection]\n"
    "ssh_args = -o ControlMaster=auto -o ControlPersist=60s -o StrictHostKeyChecking=accept-new\n"
)
# Today's settings.load, in a Python of its own as today's status runs it, printed as JSON: the password function asked
# for the placeholder's and for every VM's own.
TODAYS = r"""
import argparse, json, sys
sys.path.insert(0, sys.argv[1])
from claude_vm.status import settings
opts = argparse.Namespace(inventory=[sys.argv[2]], extra=[], names="", only="", cache="", vault_file=[],
    vault_password_file="", private_key="", host_extra="")
config = settings.load(opts)
config["password"] = {name: config["password"](name) for name in ["", *json.loads(sys.argv[3])]}
print(json.dumps(config, sort_keys=True, default=str))
"""
# The secrets the "set" fleet's vault holds, each by its row, with the name today's inventory gives it.
SECRETS = {
    "anthropic_api_key": ("vault_anthropic_api_key", "unit-test-anthropic-key"),
    "github_token": ("vault_github_token", "unit-test-github-token"),
    "tailscale_auth_key": ("vault_tailscale_auth_key", "tskey-client-unit-test"),
    "vm_password": ("vault_vm_password", "unit-test-vm-password"),
}
MACHINE = "alpha"
# A setting of each file's - the fleet's settings.yml, the host's own, client.yml - by its row's name.
SETTINGS = {
    "vm_cores": 4,
    "vm_memory_mb": 8192,
    "vm_disk_size": "64G",
    "vpn": "tailscale",
    "tailscale_ssh": True,
    "tailscale_advertise_tags": ["tag:dev"],
    "github_auth_method": "token",
    "github_login_scopes": ["workflow"],
    "vm_projects_dir": "/srv/work",
    "vm_searchdomain": "lab.internal",
    "proxmox_template_custom": "my-template",
    "editor": "zed",
    "run_forks": 7,
    "vm_ssh_options": {"ServerAliveInterval": "30"},
}
# The machine alpha's own, in the fleet's file and in client.yml.
MACHINE_SETTINGS = {"tailscale_hostname": "alpha-box", "vm_ssh_options": {"ServerAliveInterval": "20"}}
# Today's name for each that today names otherwise, or None for one no inventory gives (run_forks: ansible.cfg's forks).
TODAYS_NAMES = {"vm_ssh_options": None, "run_forks": None}
ABSENT = "<absent>"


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


@pytest.fixture
def made(home, tmp_path, pki, engine_guard, worker_fleet):
    """E4's whole fleet against the fake, its host pve at the fake's own address, its route pinned direct; a refusing
    ssh first on PATH from then on."""
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"])):
        fleet = whole_fleet(home, base, directory, pki, template=worker_fleet)
        engine_guard.first_on_path(refusing_ssh(home))
        yield fleet


def _key(where: paths.Home) -> Secret:
    return vaultkey.open(where, key_file="", key_command=())


def _put(where: paths.Home, name: str, value: object, machine: str | None = None) -> None:
    """One setting written into the file its row's home names, for the host pve (and machine)."""
    layers = overrides.read(where, HOST)
    kept = {"fleet": layers.fleet, "host": layers.host, "client": layers.client}[registry.row(name).home]
    overrides.set(where, name, value, HOST, kept.digest, machine=machine)


def _set_each(where: paths.Home) -> None:
    """A setting of each file's set, the machine's own among them, and each secret put in the vault."""
    for name, value in SETTINGS.items():
        _put(where, name, value)
    for name, value in MACHINE_SETTINGS.items():
        _put(where, name, value, MACHINE)
    key = _key(where)
    for name, (_, value) in SECRETS.items():
        sealed.put(where, key, name, Secret(value))


def _ssh_args(options: dict) -> str:
    return " ".join(f"-o {name}={value}" for name, value in options.items())


def _todays_inventory(root: Path, fleet, more: dict | None = None, machines: dict | None = None) -> Path:
    """The inventory today's status reads for the same fleet: localhost, and the Proxmox host as the example's hosts.yml
    names it at the fake's address; the example local.yml and vault.yml, and what init gives a host beside them (the
    token's user, ID and secret, the node, the pool, the route, the certificate kept beside hosts.yml); then more, and
    each machine's own in host_vars/. Returns the inventory's hosts.yml."""
    inventory = yaml.safe_load((REPO / "inventory" / "hosts.yml.example").read_text())
    inventory["all"]["hosts"] = {"localhost": {"ansible_connection": "local"}}
    inventory["all"]["children"]["proxmox"]["hosts"]["pve"].update(ansible_host="127.0.0.1", ansible_user="root")
    root.mkdir(parents=True)
    (root / "hosts.yml").write_text(yaml.safe_dump(inventory))
    group_vars = root / "group_vars" / "all"
    group_vars.mkdir(parents=True)
    examples = REPO / "inventory" / "group_vars" / "all"
    (group_vars / "defaults.yml").symlink_to(examples / "defaults.yml")
    shutil.copy2(examples / "local.yml.example", group_vars / "local.yml")
    vault = yaml.safe_load((examples / "vault.yml.example").read_text())
    shutil.copy2(fleet.home / "fleet" / "hosts" / HOST / "proxmox-trust.pem", root / "proxmox-trust.pem")
    init = {
        "proxmox_api_port": fleet.port,
        "proxmox_api_user": ENGINE_USER,
        "proxmox_api_token_id": ENGINE_TOKEN,
        "vault_proxmox_api_token_secret": fleet.secret,
        "proxmox_node": "pve",
        "proxmox_pool": ENGINE_POOL,
        "vm_ssh_route": "direct",
    }
    (group_vars / "fleet.yml").write_text(yaml.safe_dump({**vault, **init, **(more or {})}))
    if machines:
        host_vars = root / "host_vars"
        host_vars.mkdir()
        for name, values in machines.items():
            (host_vars / f"{name}.yml").write_text(yaml.safe_dump(values))
    return root / "hosts.yml"


def _todays(root: Path, inventory: Path, machines: list[str]) -> dict:
    """Today's settings.load for inventory, asked as today's status asks it, the password function asked for
    machines'."""
    done = subprocess.run(
        [sys.executable, "-I", "-c", TODAYS, str(REPO / "lib"), str(inventory), json.dumps(machines)],
        cwd=root,
        env=_env(root, CFG),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


def _new(where: paths.Home, machines: list[str]) -> dict:
    config = status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)
    config["password"] = {name: config["password"](name) for name in ["", *machines]}
    # What aw status's reader of the fleet reads by, which today's has no key of (tests/unit/test_aw_status_pool.py).
    pool = config.pop("pool")
    assert (pool["pool"], pool["host"], pool["host_flag"]) == (ENGINE_POOL, HOST, "")
    # The machines machines.yml lists, which today's reads none of: E4's fleet lists none (test_aw_status_machines.py).
    assert config.pop("listed")["machines"] == []
    # Every command the model and its drawing name, printed whole, which today's makes in the model: aw's, with no
    # host's flag where the fleet has one host (tests/unit/test_aw_status_pool.py holds each in a report).
    printed = config["fleet"]["settings"].pop("lines")
    assert printed == status_inputs.lines("") and all(line.startswith("aw ") for line in printed.values())
    assert config["fleet"]["settings"].pop("ways") == status_inputs.ways(HOST, "")
    return json.loads(json.dumps(config, sort_keys=True, default=str))


def _flat(value: object, prefix: str = "") -> dict[str, object]:
    """value by dotted path to each leaf, a list's items by their index; an empty mapping or list is a leaf."""
    if isinstance(value, (dict, list)) and value:
        items = value.items() if isinstance(value, dict) else enumerate(value)
        out: dict[str, object] = {}
        for key, inner in items:
            out.update(_flat(inner, f"{prefix}{key}."))
        return out
    return {prefix.removesuffix("."): value}


def _differences(fleet, root: Path) -> dict[str, tuple[object, object, str]]:
    """Each value that is not today's, by its dotted path: today's, the new one's, and why."""
    user_home = paths.user_home(os.environ)
    control = str(paths.control_dir(os.environ))
    owned_1x = r"(?i)(^|[;,])(agent\-warehouse|claude\-on\-proxmox){}([;,]|\Z)"
    owned = r"(?i)(^|[;,])(agent\-warehouse){}([;,]|\Z)"
    clean = "the clean slate: no name of 1.x's is read"
    client = "the host's client reads its API (pve/client.py), which alone holds the token and the certificate kept"
    one = "the one control directory, its ~ expanded (paths.control_dir)"
    return {
        "fleet.ssh_config_legacy": (str(user_home / ".ssh" / "claude-on-proxmox.conf"), "", clean),
        "fleet.settings.tags_owned.1": ("claude-on-proxmox", ABSENT, clean),
        "fleet.tag_pattern": (owned_1x.format(""), owned.format(""), clean),
        "fleet.tailscale_tag_pattern": (owned_1x.format("-tailscale"), owned.format("-tailscale"), clean),
        "vm.asked.github.marker_1x": ("./.config/claude-on-proxmox/gh-login", "", clean),
        "vm.asked.tailscale.marker_1x": ("/var/lib/claude-on-proxmox/tailscale-installed", "", clean),
        "vm.asked.tailscale.joined_1x": ("/var/lib/claude-on-proxmox/tailscale-joined", "", clean),
        "fleet.url": (f"{fleet.base}/api2/json", ABSENT, client),
        "fleet.headers.Authorization": (f"PVEAPIToken={ENGINE_USER}!{ENGINE_TOKEN}={fleet.secret}", ABSENT, client),
        "fleet.validate": (True, ABSENT, client),
        "fleet.ca_path": (str(root / "proxmox-trust.pem"), ABSENT, client),
        "fleet.trust_file": (str(root / "proxmox-trust.pem"), ABSENT, client),
        "fleet.timeout": (10.0, ABSENT, client),
        "vm.github.token_name": (ABSENT, "github_token", "the vault's own name for the token, aw's"),
        "reach.control_dir": ("~/.ansible/cp", control, one),
        "hop.control_dir": ("~/.ansible/cp", control, one),
        "hop.pinned": (ABSENT, True, "the new engine's hop: a probe's ProxyCommand makes no master (route.hop_argv)"),
        "fleet.template_wanted.build": (
            1,
            "1",
            "pve/template.py's wanted gives each field as a string, as proxmox_template_drift compares them",
        ),
        "hop.port": ("", 22, "host.yml's ssh_port is 22 unless set; today's port was ssh's own where none was set"),
        **_aw_lines(),
    }


# Each line a VM's report says to run, by its path under a VM's block, and its words after the program and the VM.
LINES = {
    "claude.login_command": "login {vm} --only claude",
    "github.login_command": "login {vm} --only github",
    "github.configure_command": "deploy {vm} --tags github_projects",
    "tailscale.login_command": "login {vm} --only tailscale",
    "tailscale.configure_command": "deploy {vm} --tags tailscale",
}


def _aw_lines(at: str = "vm", vm: str = status_inputs.PLACEHOLDER) -> dict[str, tuple[object, object, str]]:
    """Each line the block at at of VM vm says (the placeholder's, which each VM's name replaces, unless given): aw's,
    the printer's whole line, where today's is just's; and the program Tailscale's line names, which today's leaves to
    tailscale_report's default (just)."""
    why = "every line aw status says names aw, the printer's whole line"
    found = {
        f"{at}.{path}": (f"just {words}", f"aw {words}", why)
        for path, words in ((path, words.format(vm=vm)) for path, words in LINES.items())
    }
    found[f"{at}.tailscale.program"] = (ABSENT, "aw", "the program tailscale_report's line names, aw status's")
    found[f"{at}.tailscale.reconfigure_command"] = (
        ABSENT,
        f"aw deploy {vm} --only configure",
        "the line tailscale_report names to configure it again, printed whole, where today's writes its own",
    )
    found[f"{at}.tailscale.key_name"] = (ABSENT, "tailscale_auth_key", "the vault's own name for the key, aw's")
    found[f"{at}.tailscale.vault_command"] = (
        ABSENT,
        "aw vault tailscale_auth_key",
        "the line tailscale_report names to file the key, printed whole, where today's writes just vault",
    )
    return found


def _own_differences(new: dict, machines: list[str]) -> dict[str, tuple[object, object, str]]:
    """Status's own ssh options, in each reach of new, as today's were: its shared connection first."""
    shared = "-o ControlMaster=auto -o ControlPersist=60s "
    why = "only the SSH runner's ensure opens a master (ssh/connections.py): status's own options open none"
    found = {}
    reaches = [("reach", new["reach"]), *((f"per_vm.{name}.reach", new["per_vm"][name]["reach"]) for name in machines)]
    for prefix, reach in reaches:
        for key in ("own", "ssh_args"):
            found[f"{prefix}.{key}"] = (shared + reach[key], reach[key], why)
    return found


def _keys_differences(today: dict, new: dict) -> dict[str, tuple[object, object, str]]:
    """Card G50: aw status compares the listed keys with the VM user's authorized_keys, sent with its probe as
    `<type> <base64>`, never with Proxmox's copy, which configure never changes."""
    why = "aw status reads the VM user's authorized_keys against the listed keys, never Proxmox's sshkeys (card G50)"
    moved = (
        ("vm.drift.sshkeys", today["vm"]["drift"]["sshkeys"], 0),
        ("vm.asked.keys.listed", new["vm"]["asked"]["keys"]["listed"], 1),
    )
    found = {}
    for at, value, side in moved:
        for path, one in _flat(value).items():
            found[f"{at}.{path}" if path else at] = (ABSENT, one, why) if side else (one, ABSENT, why)
    return found


def _compare(today: dict, new: dict, differences: dict, machines: list[str]) -> None:
    """today and new equal path for path, once each difference is checked to be what it says."""
    flat_today, flat_new = _flat(today), _flat(new)
    differing = {
        path: (flat_today.get(path, ABSENT), flat_new.get(path, ABSENT))
        for path in sorted(flat_today.keys() | flat_new.keys())
        if flat_today.get(path, ABSENT) != flat_new.get(path, ABSENT)
    }
    expected = dict(differences)
    for path, difference in differences.items():
        if path.startswith(("vm.", "reach.")):
            for name in machines:
                expected.setdefault(f"per_vm.{name}.{path}", difference)
    unmet = {
        path: (differing.get(path), why)
        for path, (was, now, why) in expected.items()
        if differing.pop(path, None) != (was, now)
    }
    assert (differing, unmet) == ({}, {})


def test_a_probe_through_the_hop_makes_no_master_and_today_s_status_s_still_may() -> None:
    # Review 270's finding 4.
    given = {"host": "pve.invalid", "user": "root", "control_dir": "/tmp/cp"}
    for pinned, master in ((True, "no"), (False, "auto")):
        asked = SimpleNamespace(config={"hop": {**given, "pinned": pinned}}, fleet={"route": "host"}, over_ssh=True)
        settled = engine.Run.settle_route(asked)
        assert settled is not None
        assert f"ControlMaster={master}" in route.hop_option(settled["hop"], "192.0.2.60", settled["policy"])


def test_e4_s_fleet_is_today_s_settings_for_the_example_files_path_for_path(made, tmp_path) -> None:
    root = tmp_path / "today"
    today = _todays(root, _todays_inventory(root, made), [])
    new = _new(paths.home(REPO), [])
    differences = {**_differences(made, root), **_own_differences(new, []), **_keys_differences(today, new)}
    _compare(today, new, differences, [])


def test_a_setting_of_each_file_and_each_secret_set_is_today_s_settings_path_for_path(made, tmp_path) -> None:
    where = paths.home(REPO)
    _set_each(where)
    more = {
        **{name: value for name, value in SETTINGS.items() if TODAYS_NAMES.get(name, name)},
        "ansible_ssh_common_args": _ssh_args(SETTINGS["vm_ssh_options"]),
        **dict(SECRETS.values()),
    }
    machine = {
        "tailscale_hostname": MACHINE_SETTINGS["tailscale_hostname"],
        "ansible_ssh_common_args": _ssh_args(MACHINE_SETTINGS["vm_ssh_options"]),
    }
    root = tmp_path / "today"
    today = _todays(root, _todays_inventory(root, made, more, {MACHINE: machine}), [MACHINE])
    new = _new(where, [MACHINE])
    assert new["per_vm"][MACHINE]["vm"]["tailscale"]["hostname"] == "alpha-box"
    assert new["password"] == dict.fromkeys(["", MACHINE], SECRETS["vm_password"][1])
    assert new["vm"]["tailscale"]["key_wanted"] and not new["vm"]["tailscale"]["key_refused_locally"]
    differences = _differences(made, root)
    forks = "run_forks is client.yml's; today's is the forks of Ansible's configuration"
    differences["fleet.forks"] = (20, SETTINGS["run_forks"], forks)
    differences.update(_own_differences(new, [MACHINE]))
    differences.update(_aw_lines(f"per_vm.{MACHINE}.vm", MACHINE))
    differences.update(_keys_differences(today, new))
    _compare(today, new, differences, [MACHINE])


def test_what_is_shared_with_today_s_status_is_today_s() -> None:
    # The placeholder each VM's name replaces, and the editors' rows.
    defaults = yaml.safe_load((REPO / "inventory" / "group_vars" / "all" / "defaults.yml").read_text())
    assert status_inputs.PLACEHOLDER == todays.PLACEHOLDER
    assert defaults["claude_editors"] == status_inputs.EDITORS


# ---------------------------------------------------------------- --set for one run ----


def test_a_value_given_for_one_run_outranks_every_file(made) -> None:
    where = paths.home(REPO)
    _set_each(where)
    given = status_inputs.Opts(set=("vm_cores=6", "editor=vscode", "proxmox_template_custom=", "run_forks=3"))
    config = status_inputs.load(where, None, given, environ=os.environ)
    assert config["vm"]["drift"]["cores"] == 6
    assert config["fleet"]["settings"]["editor"] == "vscode"
    assert config["fleet"]["settings"]["template_custom"] is False
    assert config["fleet"]["forks"] == 3
    # And for a machine of its own, whose own files set none of them.
    assert config["per_vm"][MACHINE]["vm"]["drift"]["cores"] == 6
    assert status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)["vm"]["drift"]["cores"] == 4


def test_cloud_init_s_user_is_the_automation_account_where_one_is_set(made) -> None:
    """Card F23: the create sends vm_automation_user, where set, as cloud-init's user (create.settings_call), so status
    expects it there, and vm_user where none is set."""
    where = paths.home(REPO)
    assert status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)["vm"]["drift"]["ciuser"] == "dev"
    given = status_inputs.Opts(set=("vm_automation_user=aw",))
    assert status_inputs.load(where, None, given, environ=os.environ)["vm"]["drift"]["ciuser"] == "aw"


@pytest.mark.parametrize(
    ("word", "said"),
    [
        ("claude_code_settings=unit-test-given-value", "claude_code_settings may hold a secret"),
        ("unit-test-given-name=4", "--set takes a setting's name"),
        ("unit_test_given_name=4", "that is no setting's name"),
        ("vm_cores=unit-test-given-value", "vm_cores"),
    ],
)
def test_a_word_refused_is_said_before_any_file_is_read_and_never_said_back(home, word, said) -> None:
    # No fleet at all: the word is refused first, and nothing of it but a setting's name is said.
    with pytest.raises(status_inputs.Refused) as refused:
        status_inputs.load(paths.home(REPO), None, status_inputs.Opts(set=(word,)), environ=os.environ)
    assert said in refused.value.sentence
    assert "unit-test-given" not in refused.value.sentence
    assert "unit_test_given" not in refused.value.sentence
    assert not (home / "fleet").exists()


def test_a_value_that_is_one_of_the_vault_s_secrets_is_refused_never_said(made) -> None:
    where = paths.home(REPO)
    _set_each(where)
    for word in (f"github_username={SECRETS['github_token'][1]}", f"vm_projects_dir=/{SECRETS['vm_password'][1]}"):
        with pytest.raises(status_inputs.Refused) as refused:
            status_inputs.load(where, None, status_inputs.Opts(set=(word,)), environ=os.environ)
        assert "is a secret the vault holds" in refused.value.sentence
        assert all(value not in refused.value.sentence for _, value in SECRETS.values())


def test_a_vm_ssh_option_s_value_with_a_space_reaches_ssh_as_one_word(made) -> None:
    # Today's engine splits reach's ssh_args as a shell does: each pair is one word there, so a ProxyCommand with spaces
    # is the VM's own jump, as the engine reads one, never ssh's own -W and another host. The machine with options of
    # its own has a reach of its own, which the run's outrank.
    where = paths.home(REPO)
    _put(where, "vm_ssh_options", MACHINE_SETTINGS["vm_ssh_options"], MACHINE)
    jump = "ssh -W %h:%p unit-test-jumpbox"
    word = f"vm_ssh_options={{ProxyCommand: '{jump}', LocalForward: '8080 localhost:80'}}"
    config = status_inputs.load(where, None, status_inputs.Opts(set=(word,)), environ=os.environ)
    assert sorted(config["per_vm"]) == [MACHINE]
    for reach in (config["reach"], *(one["reach"] for one in config["per_vm"].values())):
        given = shlex.split(reach["given"])
        assert given == ["-o", f"ProxyCommand={jump}", "-o", "LocalForward=8080 localhost:80"]
        assert shlex.split(reach["ssh_args"])[-4:] == given
        assert route.ssh_jump(reach["given"]) == f"ProxyCommand {jump}"


@pytest.mark.parametrize(
    ("given", "machine", "said"),
    [
        ({"HostKeyAlias": "unit-test-other-vm"}, None, "vm_ssh_options sets HostKeyAlias, which only the product sets"),
        ({"LocalCommand": "touch /tmp/unit-test-given"}, MACHINE, "vm_ssh_options sets LocalCommand, which undoes"),
    ],
    ids=["for-every-machine", "a-machine-s-own"],
)
def test_a_vm_ssh_option_the_runner_refuses_is_refused_as_for_every_other_verb(made, given, machine, said) -> None:
    # The SSH runner's rule for every other verb (ssh/runner.py's _given): a HostKeyAlias before the product's own would
    # check a VM's key as another's, and a LocalCommand runs a program here for each connection. Said by the option's
    # name, never its value.
    where = paths.home(REPO)
    _put(where, "vm_ssh_options", given, machine)
    with pytest.raises(status_inputs.Refused) as refused:
        status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)
    assert said in refused.value.sentence
    assert "unit-test" not in refused.value.sentence


def test_the_run_s_environment_chooses_the_client_s_proxy_and_one_it_does_not_take_is_refused(made) -> None:
    """network_proxy: environment, as every verb's client: a CONNECT proxy carries the reads, the token inside the
    tunnel; a proxy of a scheme the transport does not take is status's Refused, in one sentence, never a traceback."""
    where = paths.home(REPO)
    environ = {key: value for key, value in os.environ.items() if "proxy" not in key.lower()}
    tunnel = _Tunnel()
    try:
        config = status_inputs.load(where, None, status_inputs.Opts(), environ={**environ, "HTTPS_PROXY": tunnel.url})
        with config["pool"]["client"] as client:
            client.version()
        assert [asked.split(b" ")[0] for asked in tunnel.asked] == [b"CONNECT"]
        assert made.secret.encode() not in tunnel.carried
    finally:
        tunnel.close()
    environ["HTTPS_PROXY"] = "socks5://127.0.0.1:9"
    with pytest.raises(status_inputs.Refused) as refused:
        status_inputs.load(where, None, status_inputs.Opts(), environ=environ)
    assert "API cannot be reached as its files say" in refused.value.sentence and "socks5" in refused.value.sentence


def test_a_host_the_vault_holds_no_token_for_is_refused_with_how_to_put_it(made) -> None:
    where = paths.home(REPO)
    sealed.remove(where, _key(where), "token", host=HOST)
    with pytest.raises(status_inputs.Refused) as refused:
        status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)
    assert "holds no token's secret for pve" in refused.value.sentence
    assert made.secret not in refused.value.sentence


def test_a_key_setting_of_another_type_than_its_row_s_is_status_s_refusal_before_the_vault_is_opened(
    made, monkeypatch
) -> None:
    """A17e: status reads the two settings it hands vaultkey.open through overrides.vault_key, inside the try that says
    overrides' refusals as its own, so a mistyped one is status's Refused in the reader's sentence and no vault is
    opened. No file or --set reaches it (resolve refuses first): resolve is made to give one."""
    resolve = overrides.resolve

    def mistyped(*args, **kwargs):
        values = resolve(*args, **kwargs)
        return {**values, "vault_key_file": dataclasses.replace(values["vault_key_file"], value=5)}

    monkeypatch.setattr(overrides, "resolve", mistyped)
    monkeypatch.setattr(vaultkey, "open", lambda *args, **kwargs: pytest.fail("the vault was opened"))
    with pytest.raises(status_inputs.Refused) as refused:
        status_inputs.load(paths.home(REPO), None, status_inputs.Opts(), environ=os.environ)
    assert refused.value.sentence == "vault_key_file takes a path and vault_key_command a list of words"


def test_the_token_is_the_host_s_client_s_alone_and_nothing_is_kept(made) -> None:
    where = paths.home(REPO)

    def files() -> list[tuple[str, int]]:
        return sorted((str(path), path.stat().st_mtime_ns) for path in made.home.rglob("*") if path.is_file())

    before = files()
    config = status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)
    assert made.secret not in json.dumps(config, default=str)
    with config["pool"]["client"] as client:
        assert client.version().major >= 9
    assert files() == before


def test_the_tailscale_block_reaches_the_line_that_files_the_key_through_found_on_aw_s_road(made) -> None:
    """Under key with no key filed, a VM never joined: aw status's block, through found.tailscale_found, names the
    vault's own name for the key, never the ValueError of a block that lost key_name and vault_command (review 258,
    1)."""
    given = status_inputs.Opts(set=("vpn=tailscale", "tailscale_auth_method=key"))
    block = status_inputs.load(paths.home(REPO), None, given, environ=os.environ)["vm"]["tailscale"]
    assert block["key_wanted"] is False
    signed_out = json.dumps({"BackendState": "NeedsLogin", "Self": {}})
    part = {"package": "installed", "marker": "x", "status": {"rc": 0, "stdout": signed_out}}
    said = found.tailscale_found(part, block, "alpha", False)
    assert said["case"] == "NeedsLogin", said
    assert "no tailscale_auth_key filed: put one in the vault (aw vault tailscale_auth_key)" in said["line"], said


def test_gh_s_line_names_the_token_as_aw_s_vault_keeps_it(made) -> None:
    given = status_inputs.Opts(set=("github_auth_method=token",))
    block = status_inputs.load(paths.home(REPO), None, given, environ=os.environ)["vm"]["github"]
    said = str(found.github_found({"found": True, "status": {"rc": 0, "stdout": "{}"}}, block, "alpha")["line"])
    assert "so set github_token, then run aw deploy alpha" in said.replace(status_inputs.PLACEHOLDER, "alpha"), said


def test_claude_code_s_method_and_unit_are_the_options_a_person_set(made) -> None:
    # Review 90b's 10: the method was fixed to native, so aw status never reached npm's read of an install.
    where = paths.home(REPO)
    config = status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)
    vm = config["vm"]
    assert (vm["claude"]["method"], vm["claude"]["unit"]) == ("native", "claude-remote-control")
    given = status_inputs.Opts(set=("claude_code_install_method=npm", "claude_code_remote_control_service=rc-alpha"))
    vm = status_inputs.load(where, None, given, environ=os.environ)["vm"]
    assert (vm["claude"]["method"], vm["claude"]["unit"]) == ("npm", "rc-alpha")
    assert vm["asked"]["claude"] == {"unit": "rc-alpha", "npm": True}
