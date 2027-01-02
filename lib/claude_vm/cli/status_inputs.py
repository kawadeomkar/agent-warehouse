"""aw status's settings, worked out in this process from the fleet's files (§16.3): `load` gives the status engine
(lib/claude_vm/status/engine.py) the one dict it reads, key for key, as 2.x's status/settings.py's `load` gave it until
K27 deleted that, made from the registry's defaults under the overrides - the fleet's settings.yml, the host's own file
and client.yml - with the run's `--set` values on top of them all, and the host's host.yml, its anchor and the vault's
secrets. No Ansible is asked, nothing is kept: every value is worked out again at each run.

What `--set` gives is typed by fleet/overrides.py's `run_values` before any file is read, so a name that is no
setting's, a secret's row and a value of the wrong type are each refused first, never said back; once the vault is
open, a value that is one of its secrets is refused too. Then the host is the one fleet/hosts.py's `reach` picks: the
one `--host` names, the one the VMs named are on as their aliases record, client.yml's current host, the fleet's one.
Its API is read by the client every other verb opens it with (fleet/opened.py's client_for), which alone holds the token
and the certificate the host keeps.

Nothing of 1.x's is named (the clean slate). The lines a VM's report says to run are aw's, each the printer's whole
line (schema/printer.py), and the program Tailscale's line names is aw's (status/lines.py's tailscale_report, which
takes it). Status's own ssh options open no shared connection (OWN_SSH): the engine opens a master in one place.

Beside the settings, `load` gives under "pool" what aw status's reader of the fleet reads by
(lib/claude_vm/cli/status_pool.py): the host's pool, which init writes and without which nothing is read, what the
token may read beyond it (proxmox_audit_scope), the base template the settings name, the fleet's home, for this
computer's jobs, and the host a line names.

Of the status engine it imports nothing: what it shares with it - the placeholder each VM's name replaces in what is
known of one VM (status/inputs.py's PLACEHOLDER) - is held equal by tests/unit/test_aw_status_inputs.py. The gh
login's marker on a VM is guest/states.py's and the ssh program the SSH runner's, each named once.
"""

from __future__ import annotations

import dataclasses
import shlex
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from claude_vm import checks
from claude_vm.editors.registry import editor_servers
from claude_vm.fleet import hosts, overrides, paths, registry, sealed, secrets, vaultkey
from claude_vm.fleet import machines as machines_file
from claude_vm.fleet import opened as opened_hosts
from claude_vm.fleet import record as fleet_record
from claude_vm.guest import keys as guest_keys
from claude_vm.guest import marker, states
from claude_vm.guest.layer2 import remote_control
from claude_vm.hosts import model
from claude_vm.pve import template
from claude_vm.pve.client import Proxmox
from claude_vm.schema import printer, switches
from claude_vm.schema.printer import said
from claude_vm.schema.words import Line
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.status import held as status_held
from claude_vm.status import model as status_model
from claude_vm.status.lines import checkouts_unnamed, github_app_on

# The name what is known of one VM is worked out for, which the engine replaces with each VM's own (for_vm):
# status/inputs.py's PLACEHOLDER.
PLACEHOLDER: Final = "status_placeholder.vm"
UNFILLED: Final = "unfilled"
VPN: Final = "vpn"

# The editors, by their key, as status lists them (claude_editors): each one's name, for the line
# under ACCESS, and the window its server shows on a VM (editors/registry.py's editor_servers).
EDITORS: Final[Mapping[str, Mapping[str, Any]]] = {
    "vscode": {
        "name": "VS Code",
        "family": "vscode",
        "window_tasks": True,
        "claude_terminal": "started",
        "cli_candidates": ["code"],
        "server": {"argv0_contains": ".vscode-server", "argv_has": ["--type=extensionHost"]},
    },
    "zed": {
        "name": "Zed",
        "family": "zed",
        "window_tasks": False,
        "claude_terminal": "listed",
        "cli_candidates": ["zeditor", "zed"],
        "version_re": "^Zed ",
        "server": {"argv0_name_prefix": "zed-remote-server", "argv1": "run"},
    },
}

# What the settings give every run alike: how a VM is reached, what its probe is asked, and where the probe looks.
PYTHON: Final = "/usr/bin/python3"
BECOME_EXE: Final = "/usr/bin/sudo"
# Status's own ssh options, first on ssh's line, as status's engine takes them: the host key held to what this
# computer knows, never taken or updated. No shared connection (ControlMaster=auto, ControlPersist): only the
# SSH runner's ensure opens a master (ssh/connections.py), so a probe rides a connection that is open and opens none.
OWN_SSH: Final = "-o StrictHostKeyChecking=yes -o UpdateHostKeys=no"
ASKED_LIMIT: Final = 25
# The program every line a report says names, aw from the new engine (the owner's word 1).
PROGRAM: Final = "aw"
# §16.3
LISTED: Final = overrides.ADOPTED
SYSTEM_ROOT: Final = "/"
SYSTEM_TIMEOUT: Final = 5
# Claude Code's method, the role's option passed through, its own default where none is set: layer 2's steps read the
# same (guest/layer2/remote_control.py). Remote Control's unit is read through remote_control.unit().
INSTALL_METHOD: Final = "claude_code_install_method"
# The gh login's marker as the settings give the probe it, from the VM user's home.
GH_MARKER: Final = "./" + states.GITHUB_MARKER.removeprefix("~/")
TAILSCALE_DIR: Final = "/var/lib/agent-warehouse"
TAILSCALE_FOREIGN: Final = (
    "/usr/sbin/tailscaled",
    "/usr/local/sbin/tailscaled",
    "/usr/local/bin/tailscaled",
    "/snap/bin/tailscale",
)
TAILSCALE_ADMIN: Final = "https://login.tailscale.com/admin/machines"
TWIN: Final = (
    "two hosts hold a VM of this name, and at a controller GitHub's token and Tailscale's web login are asked of no"
    " host, so no line here signs this one in"
)
KNOWN_HOSTS: Final = "agent-warehouse.known_hosts"
# The machines this computer reaches by a name of its own, which no VM may be named after: the run's host and the
# fleet's other hosts are added to it.
LOCALHOST: Final = "localhost"


class Refused(Exception):
    """aw status cannot read as the fleet's files say: one sentence, which never says a value given or a secret."""

    def __init__(self, sentence: str, notes: Sequence[model.Note] = ()) -> None:
        self.sentence = sentence
        self.notes = tuple(notes)
        super().__init__(sentence)


@dataclass(frozen=True)
class Opts:
    """The run's words, as the engine reads its options (status/inputs.py's Opts): the VMs named, comma-joined; the
    sections; --json; and the folder apt's answers are kept in, "" for none. set is the run's --set words as typed,
    which load types. emit is a host's read's, which another run draws."""

    names: str = ""
    only: str = ""
    json: bool = False
    set: tuple[str, ...] = ()
    cache: str = ""
    emit: bool = False


def _words(error: BaseException) -> str:
    """A refusal of fleet/'s, made this module's sentence: no "error: " before it."""
    return str(error).removeprefix("error: ")


def _names(opts: Opts) -> tuple[str, ...]:
    """The VMs named, as Proxmox takes a name: my_vm is my-vm, as hosts/model.py's Request takes them."""
    return tuple(name.replace("_", "-") for name in opts.names.split(",") if name)


# ---------------------------------------------------------------------------------------------- the secrets ----


def _secrets(opened: Mapping[str, Secret]) -> dict[tuple[str, str | None], Secret]:
    """The vault's map, by each entry's row and owner: (name, None) for the fleet's, (name, host or machine) for one's
    own. An entry no row names is left out, as engine/fleet.py's reader leaves it."""
    found = {}
    for entry, value in opened.items():
        try:
            row, owner = secrets.parsed(entry)
        except secrets.Refused:
            continue
        found[(row.name, owner)] = value
    return found


def _held(found: Mapping[tuple[str, str | None], Secret]) -> status_held.Held:
    """What the vault's map holds of status's names (status/held.py), the fleet's own: never what it holds."""
    return status_held.of({name: found.get((name, None)) for name in status_held.NAMES})


def held_fields(inputs: Mapping[str, Any], held: status_held.Held) -> dict[str, dict[str, object]]:
    """The parts of a VM's block that turn on the fleet's secrets, from inputs, the settings they read (UNFILLED's),
    and held, what is held of them: whether the Anthropic API key and the GitHub token are set, Remote Control wanted
    (remote_control.wanted), and the Tailscale key wanted, refused here where it is a client's secret and no tag is."""
    api_key = "anthropic_api_key" in held.names
    token_set = "github_token" in held.names
    method = str(inputs["github_auth_method"])
    key_wanted = inputs["tailscale_auth_method"] != "web" and "tailscale_auth_key" in held.names
    wanted = remote_control.wanted(
        inputs["claude_code_remote_control"], api_key and "anthropic_api_key" not in held.blank
    )
    return {
        "claude": {"api_key": api_key, "remote_control_wanted": wanted},
        "github": {"token_wanted": method == "token" or (method == "auto" and token_set), "token_set": token_set},
        "tailscale": {
            "key_wanted": key_wanted,
            "key_refused_locally": key_wanted and held.client and not inputs["tags"],
        },
    }


def filled(block: dict[str, Any], held: status_held.Held) -> None:
    """A VM's block worked out with no vault (load's unvaulted), its UNFILLED inputs taken out, filled with held's
    parts (held_fields), as the block a vault opened gives."""
    inputs = block.pop(UNFILLED)
    for part, fields in held_fields(inputs, held).items():
        block[part] = {**block[part], **fields}


# ------------------------------------------------------------------------------------- what one VM is known as ----


# Each command status's model and drawing name, by the key status/model.py's _line and tui/status.py read it under: its
# verb and values, the VM's name status/model.py's LINE_NAME where it names one, so that each VM's is put in its place.
LINES: Final[dict[str, tuple[str, Mapping[str, object]]]] = {
    "deploy": ("deploy", {"names": [PLACEHOLDER]}),
    "deploy_all": ("deploy", {}),
    "repair": ("deploy", {"names": [PLACEHOLDER], "only": "provision", "set": ["proxmox_vm_force_update=true"]}),
    "ssh_config": ("deploy", {"only": "ssh-config"}),
    "configure": ("deploy", {"names": [PLACEHOLDER], "only": "configure"}),
    "remove_key": ("deploy", {"names": [PLACEHOLDER], "only": "configure", "remove_key": printer.PLACEHOLDER}),
    "claude_code": ("deploy", {"names": [PLACEHOLDER], "tags": "claude_code"}),
    "tailscale": ("deploy", {"names": [PLACEHOLDER], "tags": "tailscale"}),
    "template": ("deploy", {"only": "template"}),
    "destroy": ("destroy", {"names": [PLACEHOLDER]}),
    "status": ("status", {}),
    "status_one": ("status", {"names": [PLACEHOLDER]}),
    "help_status": ("help", {"command": "status"}),
    "code_form": ("code", dict.fromkeys(("name", "project", "session"), printer.PLACEHOLDER)),
}


def lines(host: str) -> dict[str, str]:
    """LINES, each the printer's whole line, ending --host <host> where host is not "" (a fleet of more than one host);
    init's names the host by its own --host."""
    flagged = ("deploy", "status", "code", "destroy")
    printed = {
        key: printer.line(verb, values, refused=False, host_flag=host if verb in flagged else "")
        for key, (verb, values) in LINES.items()
    }
    printed["init"] = printer.line("init", {"host": host} if host else {}, refused=False, host_flag="")
    return printed


def ways(name: str, host: str) -> dict[str, str]:
    """What status/model.py says to do where its own words name a file or a setting of an inventory's, said of the
    fleet's, by the key its printed_line reads each under: name is the run's host, and host as lines takes it; with no
    host ("", a read of the listed machines alone) none of a Proxmox host's. The VM a sentence names is LINES'
    placeholder."""
    own = {
        "keys": said(
            "check vm_ssh_public_keys against the key this machine offers: {keys} shows them",
            {"keys": Line("settings", {"name": "vm_ssh_public_keys", **({"host": host} if host else {})})},
        ),
        "disk": said(
            "free space on {vm}, or grow its disk in Proxmox (the VM's Hardware) and restart it", {"vm": PLACEHOLDER}
        ),
        "jump": said(
            "a jump in vm_ssh_options is its route, never the hop through the Proxmox host: check that jump in"
            " {client}, for every VM or under machines for this one, or take it out",
            {"client": paths.CLIENT},
        ),
        "tailscale_key": "Tailscale is not signed in; tailscale_auth_key joins it",
    }
    if not name:
        return own
    of_host = {
        "file": f"{hosts.HOSTS_REL}/{name}/{hosts.HOST_FILE}",
        "init": Line("init", {"host": name}),
        "checks": Line("init", {"host": name, "check": True}),
        "vault": Line("vault", {"name": "token", "host": name}),
    }
    return {
        **own,
        "proxmox_address": said(
            "check the address in {file}, and that the Proxmox host is up: {checks} says what answers there", of_host
        ),
        "proxmox_token": said(
            "a token named otherwise goes in {file} as token_user and token_id, and {vault} puts a wrong secret right",
            of_host,
        ),
        "proxmox_privileges": said(
            "{init} at a terminal, with root SSH to the host, offers to add what the token's role lacks", of_host
        ),
        "proxmox_misnamed": said(
            "give the host, in {file}, a name or address its certificate holds - on a tailnet, the node's own name,"
            " which MagicDNS resolves there - or have {init} keep the node's own certificate as the host's anchor,"
            " which is held to its fingerprint and not to a name",
            of_host,
        ),
        "proxmox_expired": said(
            "renew it on the Proxmox host; where this computer keeps the host's own certificate, {init} then reads the"
            " new one and asks before it keeps it in the old one's place",
            of_host,
        ),
        "proxmox_clock": said(
            "if this computer's clock is behind, set it right; if not, the host's clock was ahead when the certificate"
            " was made: renew it there, and where this computer keeps the host's own certificate, {init} then reads"
            " the new one",
            of_host,
        ),
        "proxmox_certificate": said(
            "if Proxmox renewed it, or the host was reinstalled, {init} reads the host's own and asks before it trusts"
            " one in its place; if not, something else may answer at that address",
            of_host,
        ),
    }


def _commands(
    name: str, host: str, *, listed: bool = False, controlled: bool = False, twin: bool = False
) -> dict[str, str]:
    """The lines a VM's report says to run, in aw's words: each the printer's whole line,
    ending --host <host> where the fleet has more than one host (host "" where it has one); listed, of a machine
    machines.yml lists, whose configure is its whole one, never one role's (§16.3); controlled, read at a controller,
    whose GitHub and Tailscale sign-ins take no host (§16.11), so their lines end with none, and twin, of a name two
    hosts hold there, which neither line can name alone, so each is ""."""

    def line(verb: str, values: Mapping[str, object], flag: str = host) -> str:
        return printer.line(verb, {"names": [name], **values}, refused=False, host_flag=flag)

    def unhosted(only: str) -> str:
        return "" if twin and controlled else line("login", {"only": only}, "" if controlled else host)

    configure = line("deploy", {"only": "configure"})
    return {
        "claude_login": line("login", {"only": "claude"}),
        "github_login": unhosted("github"),
        "github_configure": configure if listed else line("deploy", {"tags": "github_projects"}),
        "tailscale_login": unhosted("tailscale"),
        "tailscale_configure": configure if listed else line("deploy", {"tags": "tailscale"}),
        "reconfigure": configure,
    }


def _listed(value: object) -> list[str]:
    assert isinstance(value, (list, tuple))
    return list(value)


def _keys(value: object) -> list[str]:
    """The listed keys as the probe compares them, `<type> <base64>`, each a key sshd would read (guest/keys.py)."""
    found = (guest_keys.parsed(str(line)) for line in _listed(value))
    return [f"{key.type} {key.data}" for key in found if key is not None]


def _controllers(ours: fleet_record.FleetRecord | None) -> list[str]:
    """The keys of the active controllers the fleet's record names, `<type> <base64>`, which status names no line of:
    a retired one's line left on a machine is named, with what takes it out (J13a, review 530's L4)."""
    if ours is None:
        return []
    return [each.key for each in ours.controllers if each.state == fleet_record.ACTIVE]


def _readers(ours: fleet_record.FleetRecord | None) -> dict[str, list[str]]:
    """The IDs of the fleet's controller and the active controllers its record names, and the probe keys it keeps of
    them, whose read job's lines (card L84) status names none of: {} where it keeps none."""
    if ours is None:
        return {}
    active = [each.controller for each in ours.controllers if each.state == fleet_record.ACTIVE]
    ids = list(dict.fromkeys([ours.controller, *active] if ours.controller != fleet_record.NONE else active))
    keys = list(dict.fromkeys(each.reader for each in ours.controllers if each.reader and each.controller in ids))
    return {"controllers": ids, "keys": keys} if keys else {}


def _count(value: object) -> int:
    assert isinstance(value, int)
    return int(value)


def _vm(
    values: Mapping[str, overrides.Value],
    name: str,
    hostname: str,
    host: str,
    held: status_held.Held | None,
    *,
    listed: bool = False,
    alias: str = "",
    controller: str | None = None,
    controllers: Sequence[str] = (),
    read: Mapping[str, object] | None = None,
    controlled: bool = False,
    twin: bool = False,
) -> dict[str, object]:
    """What is known of the VM called name, tailnet name hostname: status's VM block, from the settings and what is held
    (None: inputs kept under UNFILLED), never a secret; lines as _commands makes them, a twin's blocks saying why under
    "unhosted"; listed, of a machine machines.yml lists, which no Tailscale key joins (§16.10), alias its alias;
    controller, the record's (None: no record), on which the GitHub App's opt-in waits; controllers, the record's
    controllers' keys (J13a); read, the IDs that name the read job's lines (card L84)."""
    value = {key: one.value for key, one in values.items()}
    lines = _commands(name, host, listed=listed, controlled=controlled, twin=twin)
    unhosted = {"unhosted": TWIN} if twin and controlled else {}
    vpn = str(value["vpn"])
    tailscale = vpn == "tailscale"
    tags = _listed(value["tailscale_advertise_tags"])
    method = str(value["github_auth_method"])
    inputs = {
        "claude_code_remote_control": value["claude_code_remote_control"],
        "github_auth_method": method,
        "tailscale_auth_method": value["tailscale_auth_method"],
        "tags": tags,
    }
    fields = held_fields(inputs, status_held.Held() if held is None else held)
    projects = value["vm_projects_dir"] or ""
    user = value["vm_user"]
    claude_method = value.get(INSTALL_METHOD) or remote_control.OPTIONS[INSTALL_METHOD]
    unit = remote_control.unit(value)
    return {
        **({UNFILLED: inputs} if held is None else {}),
        "drift": {
            "cores": _count(value["vm_cores"]),
            "memory": _count(value["vm_memory_mb"]),
            "balloon": _count(value["vm_memory_min_mb"]),
            "onboot": True,
            "disk": value["vm_disk_size"],
            "ciuser": value.get("vm_automation_user") or user,
            "ipconfig0": value["vm_ipconfig"],
            "nameserver": _listed(value["vm_nameservers"]),
            "searchdomain": value["vm_searchdomain"],
        },
        "claude": {
            "method": str(claude_method),
            **fields["claude"],
            "unit": str(unit),
            "login_command": lines["claude_login"],
        },
        "github": {
            "user": user,
            "auth": value["github_auth"] is True,
            "auth_method": method,
            "token_name": "github_token",
            **fields["github"],
            "configure_command": lines["github_configure"],
            "login_command": lines["github_login"],
            "workflow_asked": "workflow" in _listed(value["github_login_scopes"]),
            "unnamed": "" if value["github_username"] else checkouts_unnamed(lines["github_configure"]),
            "app": github_app_on(value.get("github_app"), controller),
            "app_waits": value.get("github_app") is True and not github_app_on(True, controller),
            **({"alias": alias} if alias else {}),
            **unhosted,
        },
        "tailscale": {
            "wanted": tailscale,
            "hostname": hostname,
            "ssh": value["tailscale_ssh"] is True,
            "accept_routes": value["tailscale_accept_routes"] is True,
            "accept_dns": value["tailscale_accept_dns"] is True,
            "advertise_tags": tags,
            "login_server": value["tailscale_login_server"],
            "auth_method": value["tailscale_auth_method"],
            **fields["tailscale"],
            **({"key_not_allowed": True} if listed else {}),
            "admin_page": "your control server" if value["tailscale_login_server"] else TAILSCALE_ADMIN,
            "configure_command": lines["tailscale_configure"],
            "login_command": lines["tailscale_login"],
            **unhosted,
            "reconfigure_command": lines["reconfigure"],
            "key_name": "tailscale_auth_key",
            "vault_command": printer.line("vault", {"name": "tailscale_auth_key"}, refused=False),
            # The program the line's own words name (status/lines.py's tailscale_report).
            "program": PROGRAM,
        },
        "vpn": vpn,
        "projects_dir": projects,
        "asked": {
            "user": user,
            "limit": ASKED_LIMIT,
            "system": {
                "root": SYSTEM_ROOT,
                "upgrades": True,
                "timeout": SYSTEM_TIMEOUT,
                "editors": editor_servers(EDITORS),
            },
            "claude": {"unit": str(unit), **({"npm": True} if claude_method == "npm" else {})},
            "github": {"marker": GH_MARKER},
            "work": {"dir": projects},
            "keys": {
                "listed": _keys(value["vm_ssh_public_keys"]),
                **({"controllers": list(controllers)} if controllers else {}),
                **({"read": dict(read)} if read else {}),
            },
            "tailscale": {
                "wanted": tailscale,
                "foreign": list(TAILSCALE_FOREIGN),
                "marker": f"{TAILSCALE_DIR}/tailscale-installed",
                "joined": f"{TAILSCALE_DIR}/tailscale-joined",
            },
            **({"adopted": marker.PATH} if listed else {}),
        },
    }


def _given(options: object) -> str:
    """The person's own ssh options for the VMs, as the words ssh is given after status's own (the ssh common and
    extra arguments, the two joined by a space): held as the SSH runner holds them for every other verb
    (runner._given: no option the product sets, such as HostKeyAlias, none that undoes what a connection holds, such
    as LocalCommand, each value one line), then -o and the pair as one shell-quoted word, in their order, since status's
    engine splits the line as a shell does. Refused in the runner's words, which name an option, never a value."""
    try:
        pairs = runner._given(options or {})
    except runner.Refused as refused:
        raise Refused(str(refused)) from None
    common = " ".join(f"-o {shlex.quote(f'{name}={value}')}" for name, value in pairs)
    return f"{common} "


def _reach(values: Mapping[str, overrides.Value], known_hosts: str, control_dir: str) -> dict[str, object]:
    """How a VM is reached, but for its address: status's REACH, over ssh as the VM user, status's own options first."""
    given = _given(values["vm_ssh_options"].value)
    return {
        "user": values["vm_user"].value,
        "port": "",
        "key": values["claude_ssh_identity_file"].value or "",
        "python": PYTHON,
        "ssh_args": f"{OWN_SSH} {given}",
        "known_hosts": known_hosts,
        "ssh_executable": values["ssh_executable"].value or runner.SSH_PROGRAM,
        "control_dir": control_dir,
        "become": True,
        "become_exe": BECOME_EXE,
        "own": OWN_SSH,
        "given": given,
    }


# ------------------------------------------------------------------------------------------------ the fleet ----


def _fleet(
    layout: hosts.Layout,
    reached: hosts.Reached | None,
    values: Mapping[str, overrides.Value],
    host_flag: str,
    known_hosts: str,
) -> dict[str, object]:
    """What the fleet is read by, and the report's own settings: status's FLEET block. Its API block is the client's
    (_pool's), which alone knows the token and the certificate the host keeps. reached None: a read of the listed
    machines alone, which names no host."""
    value = {key: one.value for key, one in values.items()}
    name = reached.host.name if reached else ""
    others = [other.name for other in reached.others] if reached else []
    label = str(value["vm_label"])
    custom = str(value["proxmox_template_custom"] or "")
    base = custom or str(value["proxmox_template_name"])
    editor = str(value["editor"])
    vpn = str(value["vpn"])
    aliases = paths.user_home(layout.environ).joinpath(*hosts.ALIASES)
    return {
        "template_name": base,
        "storage": value["proxmox_storage"],
        "nic": value["proxmox_nic"],
        "ssh_config": value["claude_ssh_config"] is True,
        "ssh_config_file": str(aliases),
        "hosts": list(dict.fromkeys([LOCALHOST, *([name] if name else []), *others])),
        "forks": _count(value["run_forks"]),
        "route": value["vm_ssh_route"],
        "settings": {
            "tag": label,
            "api_user": reached.fields.token_user if reached else "",
            "api_token": reached.fields.token_id if reached else "",
            "template_name": base,
            "template_custom": bool(custom),
            "template_vmid": None if custom else value["proxmox_template_vmid"],
            "template_rebuild": value["proxmox_template_rebuild"] is True,
            "storage": value["proxmox_storage"],
            "nic": value["proxmox_nic"],
            "pool": value["proxmox_pool"] or "",
            "tailscale_enabled": vpn == "tailscale",
            "vpn": vpn,
            "tailscale_off": f"vpn is {vpn}",
            "vm_user": value["vm_user"],
            "known_hosts": known_hosts,
            "editor": editor,
            "editor_name": str(EDITORS.get(editor, {}).get("name") or editor),
            "editor_names": {key: str(row.get("name", "")) for key, row in EDITORS.items()},
            "host_flag": host_flag,
            # Every command the report and its drawing name, printed whole for this host (status/model.py's _line).
            "lines": lines(name if others else ""),
            "ways": ways(name, name if others else ""),
        },
    }


def _hop(reached: hosts.Reached, values: Mapping[str, overrides.Value], control_dir: str) -> dict[str, object]:
    """The Proxmox host's own settings, for the hop through it where the VMs are reached through it: host.yml's address,
    account, port and jump, and this computer's key and ssh for it; pinned, as the new engine's hop is
    (route.hop_settings)."""
    fields = reached.fields
    return {
        "name": reached.host.name,
        "host": fields.address,
        "user": fields.ssh_user,
        "port": fields.ssh_port,
        "key": values["ssh_identity_file"].value or "",
        "ssh_executable": values["ssh_executable"].value or runner.SSH_PROGRAM,
        "control_dir": control_dir,
        "jump": fields.jump,
        "pinned": True,
    }


def _machines(home: paths.Home, host: str, environ: Mapping[str, str]) -> list[str]:
    """The machines of host that a file sets a setting of their own for: the fleet's settings.yml's and client.yml's,
    each kept under <host>/<machine>."""
    layers = overrides.read(home, host, environ=environ)
    keys = [*layers.fleet.machines, *layers.client.machines]
    return sorted({key.split("/", 1)[1] for key in keys if key.startswith(f"{host}/")})


def _known_hosts(environ: Mapping[str, str]) -> str:
    """The product's own known-hosts file, every machine's key under its identity."""
    return str(paths.user_home(environ).joinpath(*hosts.ALIASES).parent / KNOWN_HOSTS)


def _aliased(environ: Mapping[str, str], fleet_id: str) -> list[str]:
    """The machines whose alias the managed SSH config holds for the fleet fleet_id (status/model.py's
    status_listed_aliases); none where the file is not there or cannot be read."""
    try:
        text = paths.user_home(environ).joinpath(*hosts.ALIASES).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return status_model.status_listed_aliases(text, fleet_id)


def _exported(
    fleet: paths.Home, ours: fleet_record.FleetRecord | None, environ: Mapping[str, str]
) -> tuple[list[str], list[str]]:
    """The machines the export's machines.yml lists that ours' retire under way imported (mode.JOINED in its
    paths.retire_record) and those of them this computer made its own since (mode.MINE), by name: none outside a
    retire, for another controller's, or where unread, which the retire says (card L98b)."""
    import json

    from claude_vm.fleet import mode

    retire = ours.retiring if ours is not None else None
    if retire is None:
        return [], []
    try:
        kept = json.loads(paths.retire_record(fleet).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], []
    text = kept.get(mode.JOINED) if isinstance(kept, dict) and kept.get("controller") == retire.controller else None
    if not isinstance(text, str) or not text:
        return [], []
    handed = paths.Handed(text, "", "", lambda host: overrides.read(fleet, host, environ=environ))
    try:
        found = machines_file.load(dataclasses.replace(fleet, handed=handed), vms=())
    except machines_file.Refused:
        return [], []
    mine = kept.get(mode.MINE)
    held = [one for one in mine if isinstance(one, str)] if isinstance(mine, list) else []
    return [machine.name for machine in found], held


def listed(
    fleet: paths.Home,
    run: Mapping[str, object],
    names: Sequence[str],
    *,
    environ: Mapping[str, str],
    fleet_id: str = "",
    controller: str | None = None,
    controllers: Sequence[str] = (),
    readers: Mapping[str, list[str]] | None = None,
    ours: fleet_record.FleetRecord | None = None,
) -> dict[str, Any]:
    """What aw status reads the machines machines.yml lists by (cli/status_pool.py's Listed): each one, of names alone
    where names are given (in any case), known as a VM is, reached at its own address, port and account with its host
    key checked under its identity alone, with its alias of the fleet fleet_id, if any, its marker read for that fleet
    and the record's controller, controllers' keys and, with fleet_id, readers' (_vm's read) handed in, ours' retire's
    line (mode.left: L25e) and ways off (mode.joined); or machines.yml's refusal. No secret is held against one."""
    from claude_vm.fleet import mode

    known_hosts, control_dir = _known_hosts(environ), str(paths.control_dir(environ))
    given: dict[str, Any] = {"home": fleet, "known_hosts": known_hosts, "machines": [], "refused": ""}
    try:
        found = machines_file.load(fleet, vms=())
    except machines_file.Refused as error:
        return {**given, "refused": _words(error)}
    asked = {name.lower() for name in names}
    aliased = _aliased(environ, fleet_id) if found and fleet_id else []
    rows = []
    own = [machine.name for machine in found]
    exported, mine = _exported(fleet, ours, environ)
    left = mode.left(ours, [*own, *exported]) if ours is not None else None
    ways = mode.joined(ours, exported, [*own, *mine]) if ours is not None else []
    given = {**given, "left": left or "", "ways": ways}
    for machine in found:
        if asked and machine.name.lower() not in asked:
            continue
        try:
            own = overrides.resolve(fleet, overrides.ADOPTED, run, machine=machine.name, environ=environ)
        except (overrides.Refused, paths.Refused) as error:
            raise Refused(_words(error)) from None
        own = {**own, "vm_user": dataclasses.replace(own["vm_user"], value=machine.user)}
        identity = runner.listed_identity(machine.name)
        hostname = own["tailscale_hostname"].value or registry.tailnet_label(machine=machine.name)
        reach = _reach(own, known_hosts, control_dir)
        held = f"{checks.vm_ssh_args('', known_hosts)} -o HostKeyAlias={identity}"
        alias = machine.name in aliased if own["claude_ssh_config"].value is True else None
        named = machine.name if alias else ""
        vm = _vm(
            own,
            machine.name,
            str(hostname),
            "",
            status_held.Held(),
            listed=True,
            alias=named,
            controller=controller,
            controllers=controllers,
            read={"fleet": fleet_id, **readers} if fleet_id and readers else None,
        )
        vm = {**vm, "fleet_id": fleet_id}
        rows.append(
            {
                "name": machine.name,
                "identity": identity,
                "address": machine.address,
                "user": machine.user,
                "port": machine.port or 22,
                "repos": list(machine.repos) if machine.repos is not None else None,
                "alias": alias,
                "vm": vm,
                "reach": {
                    **reach,
                    "user": machine.user,
                    "port": machine.port or "",
                    "host": machine.address,
                    "ssh_args": f"{reach['ssh_args']} {held}",
                    "control_name": checks.vm_control_name("", f"{identity} {machine.address}"),
                },
            }
        )
    return {**given, "machines": rows}


def lists(fleet: paths.Home) -> bool:
    """Whether the fleet's machines.yml lists a machine, or is refused, which a read of every host reads (or says) once,
    apart."""
    try:
        return bool(machines_file.load(fleet, vms=()))
    except machines_file.Refused:
        return True


def alone(fleet: paths.Home, opts: Opts, *, environ: Mapping[str, str]) -> bool:
    """Whether a run reads the listed machines alone: the fleet has no Proxmox host and a machines.yml, or every name
    given is a machine machines.yml lists."""
    if not lists(fleet):
        return False
    names = _names(opts)
    try:
        if not names:
            return not hosts.Layout(fleet, environ).folders()
        found = {machine.name.lower() for machine in machines_file.load(fleet, vms=())}
    except (hosts.Refused, machines_file.Refused):
        return False
    return all(name.lower() in found for name in names)


def hostless(fleet: paths.Home, opts: Opts, *, environ: Mapping[str, str]) -> dict[str, object]:
    """load's dict for a read of the listed machines alone, which names no host: no Proxmox, no vault, no password, and
    under "listed" what listed gives. Refused as load refuses, before anything is read."""
    run = _run_values(opts, (), environ)
    try:
        values = overrides.resolve(fleet, overrides.ADOPTED, run, environ=environ)
    except (overrides.Refused, paths.Refused) as error:
        raise Refused(_words(error)) from None
    known_hosts = _known_hosts(environ)
    try:
        ours = fleet_record.read(fleet)
    except fleet_record.Refused as error:
        raise Refused(_words(error)) from None
    controller, held = (ours.controller if ours else None), _controllers(ours)
    return {
        "fleet": _fleet(hosts.Layout(fleet, environ), None, values, "", known_hosts),
        "vm": _vm(
            values,
            PLACEHOLDER,
            registry.tailnet_label(machine=PLACEHOLDER),
            "",
            status_held.Held(),
            controller=controller,
            controllers=held,
        ),
        "reach": _reach(values, known_hosts, str(paths.control_dir(environ))),
        "per_vm": {},
        "inventory": {},
        "run": {"names": list(_names(opts)), "only": opts.only},
        "password": lambda _machine="": "",
        "listed": listed(
            fleet,
            run,
            _names(opts),
            environ=environ,
            fleet_id=ours.fleet if ours else "",
            controller=controller,
            controllers=held,
            readers=_readers(ours),
            ours=ours,
        ),
    }


# ------------------------------------------------------------------------------------------------- loading ----


def _run_values(opts: Opts, known: Sequence[Secret], environ: Mapping[str, str]) -> dict[str, object]:
    try:
        return overrides.run_values(opts.set, secrets=known, environ=environ)
    except overrides.Refused as error:
        raise Refused(_words(error)) from None


def every(fleet: paths.Home, *, environ: Mapping[str, str]) -> list[dict[str, object]]:
    """Each host of a fleet of several, as status/hosts.py's run takes one: its name, whether it is the current one, and
    why it cannot be read; none for a fleet of one host or none."""
    layout = hosts.Layout(fleet, environ)
    try:
        if not layout.many():
            return []
        current = layout.current_name()
        return [
            {"name": one.name, "current": one.name == current, "problem": one.problem or ""} for one in layout.every()
        ]
    except hosts.Refused as refused:
        raise Refused(_words(refused), refused.notes) from None


def none_current() -> str:
    """What a report of every host says where none is this computer's current one."""
    return said("no host is current: {host} makes one so", {"host": Line("host", {"name": printer.PLACEHOLDER})})


def unlocked(fleet: paths.Home, opts: Opts, *, environ: Mapping[str, str]) -> Secret:
    """The vault's key, opened once for every host's read (load's key). Refused as load refuses: a --set word, the
    vault that does not open."""
    run = _run_values(opts, (), environ)
    try:
        key_file, key_command = overrides.vault_key(overrides.resolve(fleet, None, run, environ=environ))
        key = vaultkey.open(fleet, key_file=key_file, key_command=key_command, environ=environ)
        opened = sealed.read(fleet, key) or {}
    except (overrides.Refused, paths.Refused, sealed.Refused) as error:
        raise Refused(_words(error)) from None
    _run_values(opts, list(opened.values()), environ)
    return key


def load(
    fleet: paths.Home,
    host: str | None,
    opts: Opts,
    *,
    environ: Mapping[str, str],
    noted: Callable[[model.Note], None] | None = None,
    key: Secret | None = None,
    unvaulted: bool = False,
    controlled: bool = False,
    twins: Collection[str] = (),
) -> dict[str, object]:
    """{"fleet", "vm", "reach", "hop", "per_vm", "inventory", "run", "password"}, as status's engine takes them, for a
    run against host (None: reach picks) of the fleet at fleet, opts' --set on top; notes on the host handed to noted;
    key the vault's where another run opened it; unvaulted (L46j): no vault, client or digest, blocks unfilled;
    controlled and twins, each twin a block of its own, as _vm takes them. Refused in one sentence before anything is
    sent: a --set word, the fleet's files not as they may be, no host, a vault that does not open or lacks the token."""
    # Typed before any file is read: a refused word is said first, and no value of it is said.
    run = _run_values(opts, (), environ)
    layout = hosts.Layout(fleet, environ)
    names = _names(opts)
    try:
        reached = hosts.reach(layout, model.Request(host=host or "", names=names, read_only=True))
    except hosts.Refused as refused:
        raise Refused(_words(refused), refused.notes) from None
    name = reached.host.name
    if noted:
        for note in reached.notes:
            noted(note)
    try:
        values = overrides.resolve(fleet, name, run, environ=environ)
        machines = _machines(fleet, name, environ)
        if key is None and not unvaulted:
            key_file, key_command = overrides.vault_key(values)
            key = vaultkey.open(fleet, key_file=key_file, key_command=key_command, environ=environ)
        opened: dict[str, Secret] = {} if key is None else sealed.read(fleet, key) or {}
        vault_keys = frozenset() if key is None else frozenset(sealed.host_keys(fleet, key))
        control_dir = str(paths.control_dir(environ))
        known_hosts = _known_hosts(environ)
        ours = fleet_record.read(fleet)
    except (overrides.Refused, paths.Refused, sealed.Refused, hosts.Refused, fleet_record.Refused) as error:
        raise Refused(_words(error)) from None
    # Once the vault is open: a value given for this run is never one of its secrets.
    if opts.set:
        run = _run_values(opts, list(opened.values()), environ)
    found = _secrets(opened)
    held = None if unvaulted else _held(found)
    tokens = {owner: secret for (row, owner), secret in found.items() if row == "token" and owner is not None}
    try:
        client = (
            None
            if unvaulted
            else opened_hosts.client_for(name, reached.fields, reached.anchor, values, tokens, environ)
        )
    except opened_hosts.Refused as error:
        raise Refused(_words(error)) from None
    host_flag = f" --host {name}" if reached.others else ""
    host_named, controllers = name if reached.others else "", _controllers(ours)
    pool = values["proxmox_pool"].value
    if not pool:
        # As fleet/opened.py's connect refuses it: the fleet's VMs are its pool's members, so nothing can be read.
        raise Refused(
            said(
                "{name} names no pool (proxmox_pool), and the fleet's VMs are its members: {init} writes it",
                {"name": name, "init": Line("init", {"host": name})},
            )
        )
    per_vm = {}
    controller = ours.controller if ours else None
    for machine in sorted({*machines, *twins}) if controlled else machines:
        try:
            own = overrides.resolve(fleet, name, run, machine=machine, environ=environ)
        except overrides.Refused as error:
            raise Refused(_words(error)) from None
        hostname = own["tailscale_hostname"].value or registry.tailnet_label(machine=machine)
        per_vm[machine] = {
            "vm": _vm(
                own,
                machine,
                str(hostname),
                host_named,
                held,
                controller=controller,
                controllers=controllers,
                controlled=controlled,
                twin=machine in twins,
            ),
            "reach": _reach(own, known_hosts, control_dir),
        }
    password = found.get(("vm_password", None))
    given = listed(
        fleet,
        run,
        names,
        environ=environ,
        fleet_id=ours.fleet if ours else "",
        controller=controller,
        controllers=controllers,
        readers=_readers(ours),
        ours=ours,
    )
    machines_listed = {str(one["name"]) for one in given["machines"]}

    def password_of(machine: str = "") -> str:
        """The VM user's password on machine, for a sudo that asks for one: read only then, and never a listed
        machine's."""
        return "" if password is None or machine in machines_listed else password.reveal()

    return {
        "fleet": _fleet(layout, reached, values, host_flag, known_hosts),
        "vm": _vm(
            values,
            PLACEHOLDER,
            registry.tailnet_label(machine=PLACEHOLDER),
            host_named,
            held,
            controller=controller,
            controllers=controllers,
            controlled=controlled,
        ),
        "reach": _reach(values, known_hosts, control_dir),
        "hop": _hop(reached, values, control_dir),
        "per_vm": per_vm,
        "inventory": {},
        "run": {"names": list(names), "only": opts.only},
        "password": password_of,
        "listed": given,
        "pool": {
            **_pool(fleet, name, host_named, values, known_hosts, client),
            "fleet": ours,
            "vault_keys": vault_keys,
            "desired": None if unvaulted else _desired(values, tokens.get(name), password),
        },
    }


def _desired(values: Mapping[str, overrides.Value], key: Secret | None, password: Secret | None) -> Callable[..., str]:
    """The digest a VM of the host, by its name, converges to now (guest/desired.py's, as configure makes it), joins
    false for one whose record keeps vpn=none (unjoined)."""

    def wanted(machine: str, joins: bool = True) -> str:
        from claude_vm.guest import desired

        chosen = desired.choices(machine, values, password=password, key=key)
        return desired.digest(values if joins else unjoined(values), chosen, desired.version())

    return wanted


def unjoined(values: Mapping[str, overrides.Value]) -> dict[str, overrides.Value]:
    """values as a VM whose record keeps vpn=none is configured by (engine/configure.py's vm_settings)."""
    return {**values, VPN: dataclasses.replace(values[VPN], value=switches.OFF[VPN])}


def _pool(
    home: paths.Home,
    name: str,
    host: str,
    values: Mapping[str, overrides.Value],
    known_hosts: str,
    client: Proxmox | None,
) -> dict[str, object]:
    """What aw status's reader of the fleet reads by (lib/claude_vm/cli/status_pool.py): the host's client, its
    pool, what the token may read beyond it, the base template the settings name with what a build of it makes and
    its route (seed: the API's), this computer's known-hosts file and its folder of jobs, and the host a line names
    ("" where the fleet has one host)."""
    value = {key: one.value for key, one in values.items()}
    return {
        "client": client,
        "host": name,
        "host_flag": host,
        "pool": str(value["proxmox_pool"]),
        "scope": str(value["proxmox_audit_scope"]),
        "base": template.Base.of(value, pool=str(value["proxmox_pool"]), host_flag=host),
        "want": template.wanted(value),
        "custom": bool(value["proxmox_template_custom"]),
        "seed": value.get("proxmox_template_route") == "api",
        "known_hosts": known_hosts,
        "jobs": str(paths.jobs_dir(home)),
    }
