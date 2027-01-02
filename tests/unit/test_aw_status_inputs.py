"""aw status's settings, worked out from the fleet's files in the command's own process
(lib/claude_vm/cli/status_inputs.py; docs/architecture/engine/3-cli.md §16.3).

For E4's fleet folder as init makes it (tests/unit/fleet_fixture.py), and for the same fleet with a setting of each
file's and each secret set, `load` gives the engine every key it reads, and each value where it differs from what 2.x's
status/settings.py's `load` gave for the inventory that said the same is the one `_differences` names, with why: until
K27 deleted that reader, these held the two equal path for path but for those, and its side is kept as the record. A
value given for one run with --set outranks every file; a secret's row, a name that is no setting's, a value of the
wrong type and a value that is one of the vault's secrets are each refused, the word given never said back, the first
three before any file is read. The person's own ssh options reach ssh each pair one word, held to the SSH runner's rule
for every other verb. `load` sends nothing, starts no ssh (a refusing one is first on PATH) and keeps nothing. What aw
status imports is held by tests/unit/test_aw_cli_imports.py alone. The lines a VM's report says are aw's, each the
printer's whole line, where 2.x's were just's (each such difference below), and `load` gives under "pool" what aw
status's reader of the fleet reads by (lib/claude_vm/cli/status_pool.py, tests/unit/test_aw_status_pool.py).
"""

from __future__ import annotations

import dataclasses
import json
import os
import shlex
from collections.abc import Mapping
from types import SimpleNamespace

import pytest
from fleet_fixture import HOST, Template, refusing_ssh, whole_fleet
from harness import ENGINE_POOL, ENGINE_TOKEN, ENGINE_USER, REPO, fake_fleet
from pki import proxmox_pki
from test_aw_status_pool import _given as _pool
from test_aw_transport import _Tunnel

from claude_vm import route
from claude_vm.cli import status_inputs, status_pool
from claude_vm.fleet import hosts, overrides, paths, registry, sealed, vaultkey
from claude_vm.fleet import record as fleet_record
from claude_vm.secret import Secret
from claude_vm.status import engine, found, lines, model
from claude_vm.status import held as status_held
from claude_vm.status import inputs as engine_inputs
from claude_vm.status.lines import checkouts_unnamed, github_app_refused
from claude_vm.tui import screen
from claude_vm.tui import status as tui_status

# The secrets the "set" fleet's vault holds, each by its row, with the name 2.x's inventory gave it.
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


def _new(where: paths.Home, machines: list[str]) -> dict:
    config = status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)
    config["password"] = {name: config["password"](name) for name in ["", *machines]}
    # What aw status's reader of the fleet reads by, which 2.x's had no key of (tests/unit/test_aw_status_pool.py).
    pool = config.pop("pool")
    assert (pool["pool"], pool["host"], pool["host_flag"]) == (ENGINE_POOL, HOST, "")
    # The machines machines.yml lists, which 2.x's read none of: E4's fleet lists none (test_aw_status_machines.py).
    assert config.pop("listed")["machines"] == []
    # Every command the model and its drawing name, printed whole, which 2.x's made in the model: aw's, with no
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


def _differences(fleet) -> dict[str, tuple[object, object, str]]:
    """Each value that is not 2.x's, by its dotted path: 2.x's, the new one's, and why."""
    user_home = paths.user_home(os.environ)
    control = str(paths.control_dir(os.environ))
    owned_1x = r"(?i)(^|[;,])(agent\-warehouse|claude\-on\-proxmox){}([;,]|\Z)"
    record = "a VM is the fleet's by its pool and record (cli/status_pool.py's Pool), never by a tag"
    clean = "the clean slate: no name of 1.x's is read"
    client = "the host's client reads its API (pve/client.py), which alone holds the token and the certificate kept"
    one = "the one control directory, its ~ expanded (paths.control_dir)"
    return {
        "fleet.ssh_config_legacy": (str(user_home / ".ssh" / "claude-on-proxmox.conf"), ABSENT, clean),
        "fleet.settings.tags_owned.0": ("agent-warehouse", ABSENT, record),
        "fleet.settings.tags_owned.1": ("claude-on-proxmox", ABSENT, record),
        "fleet.tag_pattern": (owned_1x.format(""), ABSENT, record),
        "fleet.tailscale_tag_pattern": (owned_1x.format("-tailscale"), ABSENT, record),
        "fleet.sized_tag": ("agent-warehouse-sized", ABSENT, "a VM's own size is its record's (Pool.wanted)"),
        "vm.asked.github.marker_1x": ("./.config/claude-on-proxmox/gh-login", ABSENT, clean),
        "vm.asked.tailscale.marker_1x": ("/var/lib/claude-on-proxmox/tailscale-installed", ABSENT, clean),
        "vm.asked.tailscale.joined_1x": ("/var/lib/claude-on-proxmox/tailscale-joined", ABSENT, clean),
        "fleet.url": (f"{fleet.base}/api2/json", ABSENT, client),
        "fleet.headers.Authorization": (f"PVEAPIToken={ENGINE_USER}!{ENGINE_TOKEN}={fleet.secret}", ABSENT, client),
        "fleet.validate": (True, ABSENT, client),
        "fleet.ca_path": ("proxmox-trust.pem beside hosts.yml", ABSENT, client),
        "fleet.trust_file": ("proxmox-trust.pem beside hosts.yml", ABSENT, client),
        "fleet.timeout": (10.0, ABSENT, client),
        "fleet.settings.discovery": (True, ABSENT, "status reads the fleet's VMs alone, never the inventory's"),
        "vm.github.token_name": (ABSENT, "github_token", "the vault's own name for the token, aw's"),
        "reach.control_dir": ("~/.ansible/cp", control, one),
        "hop.control_dir": ("~/.ansible/cp", control, one),
        "hop.pinned": (ABSENT, True, "the new engine's hop: a probe's ProxyCommand makes no master (route.hop_argv)"),
        "fleet.template_wanted": (
            "what a build makes, by proxmox_template_drift",
            ABSENT,
            "the template is judged by pve/template.py's judge alone (cli/status_pool.py's _template; review 433)",
        ),
        "fleet.settings.template_vmid": (
            ABSENT,
            9000,
            "the base template is the guest at its ID alone, as aw deploy judges it (status/model.py's base_template)",
        ),
        "hop.port": ("", 22, "host.yml's ssh_port is 22 unless set; 2.x's port was ssh's own where none was set"),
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
    the printer's whole line, where 2.x's was just's; and the program Tailscale's line names, which 2.x's left to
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
        "the line tailscale_report names to configure it again, printed whole, where 2.x's wrote its own",
    )
    found[f"{at}.tailscale.key_name"] = (ABSENT, "tailscale_auth_key", "the vault's own name for the key, aw's")
    found[f"{at}.tailscale.vault_command"] = (
        ABSENT,
        "aw vault tailscale_auth_key",
        "the line tailscale_report names to file the key, printed whole, where 2.x's wrote its vault recipe",
    )
    return found


def _own_differences(new: dict, machines: list[str]) -> dict[str, tuple[object, object, str]]:
    """Status's own ssh options, in each reach of new, as 2.x's were: its shared connection first; and its kind."""
    shared = "-o ControlMaster=auto -o ControlPersist=60s "
    why = "only the SSH runner's ensure opens a master (ssh/connections.py): status's own options open none"
    found = {}
    reaches = [("reach", new["reach"]), *((f"per_vm.{name}.reach", new["per_vm"][name]["reach"]) for name in machines)]
    for prefix, reach in reaches:
        for key in ("own", "ssh_args"):
            found[f"{prefix}.{key}"] = (shared + reach[key], reach[key], why)
        found[f"{prefix}.connection"] = ("ssh", ABSENT, "a VM is reached over ssh alone (status/reach.py)")
    return found


def _keys_differences(new: dict) -> dict[str, tuple[object, object, str]]:
    """Card G50: aw status compares the listed keys with the VM user's authorized_keys, sent with its probe as
    `<type> <base64>`, never with Proxmox's copy, which configure never changes."""
    why = "aw status reads the VM user's authorized_keys against the listed keys, never Proxmox's sshkeys (card G50)"
    found = {"vm.drift.sshkeys": ("Proxmox's sshkeys", ABSENT, why)}
    for path, one in _flat(new["vm"]["asked"]["keys"]["listed"]).items():
        found[f"vm.asked.keys.listed.{path}" if path else "vm.asked.keys.listed"] = (ABSENT, one, why)
    return found


# The keys the engine reads of the settings (status/engine.py), "pool" taken out by _new.
KEYS = {"fleet", "vm", "reach", "hop", "per_vm", "inventory", "run", "password"}


def _holds(new: dict, differences: dict, machines: list[str]) -> None:
    """new has every key the engine reads, and at each difference's path the new value it names (every VM's own block
    too, for a difference of the placeholder's)."""
    assert set(new) == KEYS
    flat = _flat(new)
    expected = dict(differences)
    for path, difference in differences.items():
        if path.startswith(("vm.", "reach.")):
            for name in machines:
                expected.setdefault(f"per_vm.{name}.{path}", difference)
    found = {path: flat.get(path, ABSENT) for path in expected}
    assert found == {path: now for path, (_was, now, _why) in expected.items()}


def test_a_probe_through_the_hop_makes_no_master_and_today_s_status_s_still_may() -> None:
    # Review 270's finding 4.
    given = {"host": "pve.invalid", "user": "root", "control_dir": "/tmp/cp"}
    for pinned, master in ((True, "no"), (False, "auto")):
        asked = SimpleNamespace(config={"hop": {**given, "pinned": pinned}}, fleet={"route": "host"}, over_ssh=True)
        settled = engine.Run.settle_route(asked)
        assert settled is not None
        assert f"ControlMaster={master}" in route.hop_option(settled["hop"], "192.0.2.60", settled["policy"])


def test_e4_s_fleet_gives_every_key_and_each_value_that_is_not_2x_s_as_its_difference_says(made) -> None:
    new = _new(paths.home(REPO), [])
    _holds(new, {**_differences(made), **_own_differences(new, []), **_keys_differences(new)}, [])


def test_a_setting_of_each_file_and_each_secret_set_gives_each_value_that_is_not_2x_s_as_said(made) -> None:
    where = paths.home(REPO)
    _set_each(where)
    new = _new(where, [MACHINE])
    assert new["per_vm"][MACHINE]["vm"]["tailscale"]["hostname"] == "alpha-box"
    assert new["password"] == dict.fromkeys(["", MACHINE], SECRETS["vm_password"][1])
    assert new["vm"]["tailscale"]["key_wanted"] and not new["vm"]["tailscale"]["key_refused_locally"]
    differences = _differences(made)
    forks = "run_forks is client.yml's; 2.x's was the forks of Ansible's configuration"
    differences["fleet.forks"] = (20, SETTINGS["run_forks"], forks)
    custom = "a template of the person's own (proxmox_template_custom) is found by its name, never by an ID"
    differences["fleet.settings.template_vmid"] = (ABSENT, None, custom)
    differences.update(_own_differences(new, [MACHINE]))
    differences.update(_aw_lines(f"per_vm.{MACHINE}.vm", MACHINE))
    differences.update(_keys_differences(new))
    _holds(new, differences, [MACHINE])


def test_a_vm_s_block_worked_out_with_no_vault_and_filled_from_what_is_held_is_the_vaulted_one(made) -> None:
    """Card L46j: load with no vault opened (unvaulted) leaves each VM's block unfilled; filled from what is held of the
    fleet's secrets, as a key holder tells a status read (status/held.py's facts, read back from their said form),
    it is the block the vault opened gives, the machine's own too: with E4's secrets and with each set (an OAuth
    client's Tailscale key among them), for each method of GitHub's and Tailscale's and Remote Control on or off."""
    where = paths.home(REPO)
    asked = [
        (),
        ("github_auth_method=token",),
        ("github_auth_method=auto",),
        ("vpn=tailscale", "tailscale_auth_method=key"),
        ("vpn=tailscale", "tailscale_auth_method=web"),
        ("claude_code_remote_control=true",),
        ("claude_code_remote_control=false",),
    ]
    for each in (False, True):
        if each:
            _set_each(where)
        told = status_held.read(
            status_inputs._held(status_inputs._secrets(sealed.read(where, _key(where)) or {})).said()
        )
        for given in asked:
            opts = status_inputs.Opts(set=given)
            vaulted = status_inputs.load(where, None, opts, environ=os.environ)
            bare = status_inputs.load(where, None, opts, environ=os.environ, unvaulted=True)
            blocks = [bare["vm"], *(one["vm"] for one in bare["per_vm"].values())]
            assert all(status_inputs.UNFILLED in block for block in blocks), given
            for block in blocks:
                status_inputs.filled(block, told)
            assert bare["vm"] == vaulted["vm"], given
            assert [one["vm"] for one in bare["per_vm"].values()] == [one["vm"] for one in vaulted["per_vm"].values()]


def test_the_placeholder_is_the_engine_s() -> None:
    # The placeholder each VM's name replaces, which the engine's for_vm replaces.
    assert status_inputs.PLACEHOLDER == engine_inputs.PLACEHOLDER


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
    # The engine splits reach's ssh_args as a shell does: each pair is one word there, so a ProxyCommand with spaces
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


def test_the_token_s_user_and_id_are_the_host_file_s_which_the_grant_lines_name(made) -> None:
    # A host file naming a token other than aw init's: status's grant lines name it (tests/unit/test_status.py's
    # test_a_cluster_node_s_grant_commands_name_the_host_s_token_and_draw_within_the_report_as_the_commands).
    where = paths.home(REPO)
    layout = hosts.Layout(where)
    named = {"token_user": "ops@pve", "token_id": "t1"}
    hosts.write(layout, HOST, layout.state(HOST).digest, change=lambda raw: raw.update(named))
    settings = status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)["fleet"]["settings"]
    assert (settings["api_user"], settings["api_token"]) == ("ops@pve", "t1")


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


def test_gh_s_login_as_a_github_app_s_bot_is_said_as_the_app_s_with_no_scope_lacking(made) -> None:
    """gh records an installation token's login as the App's bot, and no scopes key (experiment X78): aw status says
    the App's hourly token, with nothing left to do; past its hour, GitHub refusing it, the mint is next, as layer 2
    says it, never the device flow; a person's own refused login is not the App's, its login line next."""
    block = status_inputs.load(paths.home(REPO), None, status_inputs.Opts(), environ=os.environ)["vm"]["github"]
    bot = {"state": "success", "active": True, "host": "github.com", "login": "agent-warehouse-fake[bot]"}
    stdout = json.dumps({"hosts": {"github.com": [{**bot, "tokenSource": "hosts.yml", "gitProtocol": "https"}]}})
    said = found.github_found({"found": True, "status": {"rc": 0, "stdout": stdout}, "kind": "other"}, block, "alpha")
    assert (said["kind"], said["account"], said["left"]) == ("app", "agent-warehouse-fake[bot]", False), said
    assert "as agent-warehouse-fake[bot] with the GitHub App's hourly token" in str(said["line"]), said
    refused = {"state": "error", "error": "HTTP 401: Bad credentials (https://api.github.com/)"}
    for login, app in (("agent-warehouse-fake[bot]", True), ("molecule", False)):
        held = {**bot, **refused, "login": login, "tokenSource": "hosts.yml", "gitProtocol": "https"}
        stdout = json.dumps({"hosts": {"github.com": [held]}})
        said = found.github_found({"found": True, "status": {"rc": 0, "stdout": stdout}, "kind": "oauth"}, block, "a")
        line = str(said["line"])
        assert said["left"] is True and (line == github_app_refused(login, refused["error"])) is app, said
        assert ("--only github" in line) is not app and ("credentials.mint" in line) is app, said
    # Under github_auth_method token aw login starts no device flow: the step is configure's, a token first to file.
    where, given = paths.home(REPO), status_inputs.Opts(set=("github_auth_method=token",))
    held = {**bot, **refused, "login": "molecule", "tokenSource": "hosts.yml", "gitProtocol": "https"}
    part = {"found": True, "status": {"rc": 0, "stdout": json.dumps({"hosts": {"github.com": [held]}})}, "kind": ""}
    for filed, step in ((False, "so set github_token, then run aw deploy a "), (True, "over it: aw deploy a ")):
        if filed:
            sealed.put(where, _key(where), "github_token", Secret("ghp_" + "5" * 36))
        token = status_inputs.load(where, None, given, environ=os.environ)["vm"]["github"]
        line = str(found.github_found(part, token, "a")["line"]).replace(status_inputs.PLACEHOLDER, "a")
        assert step in line and "aw login" not in line, line
    # A marked login under auto, the token filed: which token it holds status can't know, and configure mends either.
    auto = status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)["vm"]["github"]
    line = str(found.github_found({**part, "marked": True}, auto, "a")["line"])
    assert "configuration signs gh in with it" in line and "set a token" not in line and "aw login" not in line, line


def test_under_the_github_app_s_opt_in_status_says_the_mint_and_with_no_controller_that_it_waits(made) -> None:
    """Card L29e, review 531: with no controller named in the fleet's record the opt-in waits, as aw status says, every
    line as with it off; under it gh signed out is told the mint, a login not the App's that GitHub refused is left as
    it is with the token's way on, and no line advises the device flow, gh auth refresh among it (L5)."""
    given = status_inputs.Opts(set=("github_app=true",))
    waits = status_inputs.load(paths.home(REPO), None, given, environ=os.environ)["vm"]["github"]
    assert (waits["app"], waits["app_waits"]) == (False, True), waits
    named = "0b0e3a8c-5d2f-4e61-9a7b-3c4d5e6f7a8b"
    assert lines.github_app_on(True, named) and not lines.github_app_on(True, "none")
    assert not lines.github_app_on(True, None) and not lines.github_app_on("true", named)
    assert lines.NO_CONTROLLER == fleet_record.NONE
    out = {"found": True, "status": {"rc": 0, "stdout": '{"hosts":{}}'}}
    said = found.github_found(out, {**waits, "workflow_asked": True}, "alpha")
    assert str(said["line"]).startswith(f"{lines.APP_WAITS} not signed in") and "device flow" in str(said["line"])
    under = {**waits, "app": True, "app_waits": False, "workflow_asked": True}
    said = found.github_found(out, under, "alpha")
    assert said["left"] is True and str(said["line"]).endswith(lines.GITHUB_APP_MINTS), said
    entry = {"active": True, "host": "github.com", "login": "molecule", "tokenSource": "hosts.yml"}
    refused = {**entry, "state": "error", "error": "HTTP 401: Bad credentials (https://api.github.com/)"}
    short = {**entry, "state": "success", "scopes": "repo, read:org", "gitProtocol": "https"}
    for held, kind, left in ((refused, "oauth", True), (short, "oauth", False)):
        read = {"found": True, "status": {"rc": 0, "stdout": json.dumps({"hosts": {"github.com": [held]}})}}
        said = found.github_found({**read, "kind": kind}, under, "alpha")
        line = str(said["line"])
        assert said["left"] is left and "device flow" not in line and "gh auth refresh" not in line, said
        assert ("left as it is" in line) is left and ("github_auth_method: token, then run" in line) is left, said
        off = str(found.github_found({**read, "kind": kind}, {**under, "app": False}, "alpha")["line"])
        assert "device flow" in off or "gh auth refresh" in off or "aw login" in off, off


def test_a_vm_an_agent_made_is_said_not_given_the_owner_s_github_login_with_no_to_do(tmp_path, made) -> None:
    """Card L13: a VM an agent made has the controller's GitHub login, or the vault's github_token, only by a person's
    act, so status there says it is not given, with the line that gives it, and lists no to-do for it, of its checkouts
    either; so too once the login it had of the product's or of the GitHub App's ran out. A person's VM, and an agent's
    where neither is kept, have their to-do; one signed in, or by a login of its own GitHub refused, is as any other."""
    block = status_inputs.load(paths.home(REPO), None, status_inputs.Opts(), environ=os.environ)["vm"]
    line = "aw login delta --only github"
    configure = "aw deploy delta --tags github_projects"
    block = {**block, "github": {**block["github"], "login_command": line, "configure_command": configure}}
    out, entry = {"rc": 0, "stdout": "{}"}, {"vmid": 9010, "name": "delta"}

    def read(
        agent: str, own: bool, status: Mapping[str, object], marked: bool = False, token: bool = False
    ) -> tuple[Mapping[str, object], list[str], str]:
        pool = status_pool.Pool({**_pool(tmp_path), "own": own})
        pool.read[9010] = status_pool._Read(entry, {"stage": "finished", "made_by_agent": agent})
        vaulted = {**block, "github": {**block["github"], "token_wanted": token, "token_set": token}}
        settings = pool.settled(None, vaulted, entry)["github"]
        said = found.github_found({"found": True, "status": status, "marked": marked}, settings, "delta")
        vm = {"name": "delta", "state": "running", "needs_ssh": True, "ssh": {"github": said}}
        todo = [item["text"] for item in model._ssh_items(vm, {}, True, 0.0)]
        drawn = [screen.plain(each).strip() for each in tui_status._signins_lines({"vms": [vm], "now": 0.0})[2:]]
        return said, todo, " ".join(drawn)

    said, todo, under = read("yes", True, out)
    assert said["not_given"] is True and todo == [] and str(said["line"]).endswith(f"gives it with: {line}")
    assert under.startswith("GitHub: not given (an agent's VM)") and under.endswith(line), under
    for agent, own in (("no", True), ("yes", False)):
        said, todo, under = read(agent, own, out)
        assert "not_given" not in said and str(said["line"]) in todo and not under, (agent, own, todo)
    for own in (True, False):
        said, todo, under = read("yes", own, out, token=True)
        assert said["not_given"] is True and todo == [] and under.endswith(f"gives it with: {configure}"), under
        assert "not_given" not in read("no", own, out, token=True)[0]
    account = {"active": True, "host": "github.com", "login": "octo", "tokenSource": "hosts.yml"}
    for state in ({"state": "success", "scopes": "repo, workflow"}, {"state": "error", "error": "HTTP 401: Bad"}):
        answered = {"rc": 0, "stdout": json.dumps({"hosts": {"github.com": [{**account, **state}]}})}
        assert read("yes", True, answered) == read("no", True, answered), state
    for login, marked in (("octo", True), ("agent-warehouse-fake[bot]", False)):
        lapsed = {**account, "login": login, "state": "error", "error": "HTTP 401: Bad"}
        answered = {"rc": 0, "stdout": json.dumps({"hosts": {"github.com": [lapsed]}})}
        said, todo, under = read("yes", True, answered, marked)
        assert said["not_given"] is True and todo == [] and under.startswith("GitHub: not given"), (login, todo, under)
        assert read("no", True, answered, marked)[1], login


def test_a_vm_is_read_by_what_its_record_keeps_off_its_tailscale_and_its_remote_control(made, tmp_path) -> None:
    """Card L13: on a fleet whose VMs join Tailscale, a VM whose record keeps vpn=none is read as off it, with no to-do,
    and as having no change to apply once it converged without it; another VM signed out keeps its to-do, and its
    change. One that keeps Remote Control off has no to-do to set it up, as another with none set up has."""
    joining, without = (
        status_inputs.load(paths.home(REPO), None, opts, environ=os.environ, key=_key(paths.home(REPO)))
        for opts in (status_inputs.Opts(set=("vpn=tailscale",)), status_inputs.Opts(set=("vpn=none",)))
    )
    entry, converged = {"vmid": 9010, "name": "alpha"}, without["pool"]["desired"]("alpha")
    out = json.dumps({"BackendState": "NeedsLogin"})
    part = {"package": "installed", "marker": "pending", "status": {"rc": 0, "stdout": out}}
    read = {}
    for off in (("vpn",), ()):
        pool = status_pool.Pool({**_pool(tmp_path), "desired": joining["pool"]["desired"]})
        fields = {"stage": "finished", "converged": converged, "switched_off": off}
        pool.read[9010] = status_pool._Read(entry, fields)
        settings = pool.settled(None, joining["vm"], entry)
        ssh = {"tailscale": found.tailscale_found(part if not off else {}, settings["tailscale"], "alpha", False)}
        vm = {"name": "alpha", "state": "running", "needs_ssh": True, "ssh": ssh}
        todo = [item["level"] for item in model._ssh_items(vm, {}, True, 0.0)]
        [row] = pool.fleet(None, {"vms": [entry]}, [])["vms"]
        asked = (settings["vpn"], settings["asked"]["tailscale"]["wanted"])
        read[off] = (asked, tui_status.signins(vm, 0.0)["tailscale"][0], todo, row["unapplied"])
    assert read[("vpn",)] == (("none", False), "○ off", [], "no")
    assert read[()] == (("tailscale", True), "○ needs a login", ["todo"], "yes")
    todos = {}
    for kept in ((), ("claude_code_remote_control",)):
        pool.read[9010] = status_pool._Read(entry, {"stage": "finished", "switched_off": kept})
        settings = pool.settled(None, joining["vm"], entry)
        claude = found.claude_found({"installed": True, "login": True}, settings["claude"])
        todos[kept] = [item["text"] for item in model._ssh_items({**vm, "ssh": {"claude": claude}}, {}, True, 0.0)]
    assert todos[()] and "Remote Control" in todos[()][0] and todos[("claude_code_remote_control",)] == []


def test_with_no_github_user_status_says_the_run_s_line_of_the_checkouts_and_with_one_none(made) -> None:
    read = {"found": True, "status": {"rc": 0, "stdout": "{}"}}
    unset = status_inputs.load(paths.home(REPO), None, status_inputs.Opts(), environ=os.environ)["vm"]["github"]
    said = found.github_found(read, unset, "alpha")
    assert said["unnamed"] == checkouts_unnamed(unset["configure_command"]), said
    vm = {"name": "alpha", "needs_ssh": True, "ssh": {"github": said}}
    todo = [item for item in model._ssh_items(vm, {}, True, 0.0) if item["text"] == said["unnamed"]]
    assert [(item["level"], item["source"]) for item in todo] == [("todo", "github_projects")], todo
    given = status_inputs.Opts(set=("github_username=octocat",))
    named = status_inputs.load(paths.home(REPO), None, given, environ=os.environ)["vm"]["github"]
    assert "unnamed" not in found.github_found(read, named, "alpha")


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
