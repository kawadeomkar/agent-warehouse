"""The system play's variables for one machine, a pure function of the settings (§16.10).

Layer 1 hands the system play one variables file (guest/variables.py) and an inventory of one host, and nothing else:
no group_vars, no host_vars, and no template of 2.x's wiring (its inventory defaults, which K27 deleted) is read. So
every variable the play's roles read that a person's settings decide is here, in `TABLE`: for each role of the play, in
its order, each variable of its meta/argument_specs.yml, every entry point's (for `tailscale`, whose other entries are
its entry `system`'s alone: `ENTRY`), with where its value comes from, written by hand as plain data, a
`Source` of one of five kinds:

- `setting`: the value of a row of the settings table (fleet/registry.py), by the row's name: `common_user`,
  `vscode_server_user` and `dev_tools_user` are `vm_user`'s; `common_user_ssh_public_keys` is `vm_ssh_public_keys`',
  `common_extra_packages` `vm_extra_packages`' and `vscode_server_enabled` `vscode_remote`'s; and each of the six of
  `dev_tools` that is a row of its own name is that row's;
- `chosen`: whether a row holds one value: `tailscale_wanted`, whether `vpn` is `tailscale`, as 2.x's wiring made it
  from the VPN's key (its inventory defaults), so that Tailscale's part installs the package only where
  it is the VPN;
- `machine`: the name a person chose for the machine: `common_hostname`, whose role default reads `inventory_hostname`,
  which layer 1's inventory makes the machine's identity, never its name;
- `taken`: whether the run is a controller's configure of a VM it took: `common_automation_user_taken`, handed only
  then and where an automation account is named (card L19c);
- `option`: a role's option passed through by its own name (fleet/passthrough.py), handed only where the settings hold
  it, so that where none is set the role's own default applies where the role runs, those it works out from the
  machine's facts among them (`dev_tools_docker_manage_service`, `dev_tools_deb_arch`).

`INTERNALS` names the role variables the engine hands the play itself, never by its variables, each with why:
`common_user_password`, the VMs' password from the fleet's store (D7's `vm_password`), which layer 1 puts in the
inventory as the run's own lookup beside `ansible_become_password` where the run holds one (guest/layer1.py's `ASKED`),
so that no secret is ever in the variables file (guest/variables.py) and the role's default, empty, stands where it
holds none. `PLAY` is the play's own variables: `configure_wait_for_cloud_init`, its row's value, which its opening
tasks read under any part, and `system_cloud_init_drop_in` and `system_install_helper`, its own options, which a
profile alone lays. `NAMES` is
every name of the play's own and the table's, the one list of the names the system play's variables may hold:
guest/system.py's `variables` writes no other and layer1.run's hold of the file takes no other, since an extra variable
would outrank the play's own check, a register, a role's internal or the inventory's lookup of any other name for every
task.

`role_variables(settings, target, parts, profile={})` returns the play's variables for one machine, the document
guest/system.py's `variables` writes: `settings` is fleet/overrides.py's `resolve` for the machine's run (each name's
`Value`, with the layer that set it); `target` the machine's name, one VM name as layer 1 holds it; `parts` the play's
parts the run asks for (guest/system.py's `PARTS`), whose roles' variables it gives, after the play's own; and
`profile` what a kind of machine lays over a person's settings (`profile(kind, account, own)`, from `PROFILES`: empty
for a VM): by a setting's name or an option's, each laid over a value the fleet's files set for every machine, and
under one given for the run (`--set`) or set for that one machine, which the caller leaves out of it (`own`); the
machine's account, and its having no automation account (`FIXED`), are its own whatever any layer says. Every value is
a copy. Refused, naming it, before anything is made: a part that is none of the play's, or given twice; a target that is
no VM name; a profile's name that is no setting or option of the table, or one `NEVER_LAID` names; an automation
account that is `vm_user`'s (`SAME`), one the base image has for itself (`SYSTEM`), or one beside
`common_user_passwordless_sudo` false (`SUDO_OFF`); and a name of the settings that is a role variable made
here and no row of its own name - `common_user`, made from `vm_user`, `common_hostname`, the machine's name, or the
internal `common_user_password` - which a run whose overrides set it never hands the play.
tests/unit/test_aw_guest_wiring.py holds the table to the roles' specs, and its output, setting by
setting, to what Ansible gives the same roles from an inventory.

Standard library and the patterns: the settings are read by their attributes, never by importing fleet/.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from claude_vm.schema import patterns

if TYPE_CHECKING:
    from claude_vm.fleet.overrides import Value

# Where a role variable's value comes from: a row of the settings table, whether a row holds one value, the machine's
# own name, or the role's option of the same name, passed through.
SETTING = "setting"
CHOSEN = "chosen"
MACHINE = "machine"
TAKEN = "taken"
OPTION = "option"
KINDS = (SETTING, CHOSEN, MACHINE, TAKEN, OPTION)
# The layers of a row's value that no file and no run set, and that a run set (fleet/overrides.py's DEFAULT and RUN).
DEFAULT = "default"
RUN = "run"


@dataclass(frozen=True)
class Source:
    """Where one variable's value comes from: its kind, one of KINDS, for a setting or a choice the row's name, and for
    a choice the value it is true at."""

    kind: str
    setting: str | None = None
    chosen: str | None = None


@dataclass(frozen=True)
class Internal:
    """A role variable the engine hands the play itself: the role whose it is, and why."""

    role: str
    why: str


def _row(name: str) -> Source:
    return Source(SETTING, name)


OWN = Source(OPTION)
NAMED = Source(MACHINE)

# Each role of the system play, in its order (guest/system.py's PARTS), with each variable of its
# meta/argument_specs.yml and where its value comes from.
TABLE: Mapping[str, Mapping[str, Source]] = MappingProxyType(
    {
        "common": MappingProxyType(
            {
                "common_user": _row("vm_user"),
                "common_user_shell": OWN,
                "common_user_groups": OWN,
                "common_user_passwordless_sudo": OWN,
                "common_user_groups_revoked": OWN,
                "common_user_ssh_public_keys": _row("vm_ssh_public_keys"),
                "common_automation_user": _row("vm_automation_user"),
                "common_automation_user_taken": Source(TAKEN),
                "common_timezone": OWN,
                "common_manage_hostname": OWN,
                "common_manage_user": OWN,
                "common_manage_sudo": OWN,
                "common_manage_timezone": OWN,
                "common_guest_agent": OWN,
                "common_hostname": NAMED,
                "common_harden_ssh": OWN,
                "common_ssh_path_dirs": OWN,
                "common_tmux_settings": OWN,
                "common_apt_upgrade": OWN,
                "common_apt_cache_valid_time": OWN,
                "common_apt_lock_timeout": OWN,
                "common_apt_keep_downloads": OWN,
                "common_container_virt_types": OWN,
                "common_packages": OWN,
                "common_extra_packages": _row("vm_extra_packages"),
                "common_enabled_services": OWN,
                "common_masked_units": OWN,
                "common_idle_shutdown_minutes": _row("agents_vm_idle_shutdown_minutes"),
                "common_idle_shutdown_remote_control": _row("claude_code_remote_control_service"),
            }
        ),
        "vscode_server": MappingProxyType(
            {
                "vscode_server_enabled": _row("vscode_remote"),
                "vscode_server_user": _row("vm_user"),
                "vscode_server_client_alive_interval": OWN,
                "vscode_server_client_alive_count_max": OWN,
                "vscode_server_inotify_watches": OWN,
                "vscode_server_container_virt_types": OWN,
            }
        ),
        "dev_tools": MappingProxyType(
            {
                "dev_tools_user": _row("vm_user"),
                "dev_tools_install_node": _row("dev_tools_install_node"),
                "dev_tools_install_docker": _row("dev_tools_install_docker"),
                "dev_tools_keep_existing": OWN,
                "dev_tools_docker_group": OWN,
                "dev_tools_install_gh": _row("dev_tools_install_gh"),
                "dev_tools_install_uv": _row("dev_tools_install_uv"),
                "dev_tools_install_rust": _row("dev_tools_install_rust"),
                "dev_tools_apt_packages": OWN,
                "dev_tools_node_major": _row("dev_tools_node_major"),
                "dev_tools_npm_global_packages": OWN,
                "dev_tools_docker_packages": OWN,
                "dev_tools_container_virt_types": OWN,
                "dev_tools_docker_manage_service": OWN,
                "dev_tools_deb_arch": OWN,
                "dev_tools_uv_version": OWN,
                "dev_tools_uv_arch_map": OWN,
                "dev_tools_uv_sha256": OWN,
                "dev_tools_uv_install_dir": OWN,
                "dev_tools_rust_toolchain": OWN,
                "dev_tools_rust_components": OWN,
            }
        ),
        # Its entry system's alone (ENTRY): the package, where Tailscale is the VPN. The join is layer 2's.
        "tailscale": MappingProxyType(
            {
                "tailscale_wanted": Source(CHOSEN, "vpn", "tailscale"),
                "tailscale_upload_logs": _row("tailscale_upload_logs"),
                "tailscale_daemon_flags": _row("tailscale_daemon_flags"),
                "tailscale_marker_dir": OWN,
            }
        ),
    }
)
# The entry point of a role whose variables alone the table holds, where the play imports that entry and the role's
# others are none of the play's.
ENTRY: Mapping[str, str] = MappingProxyType({"tailscale": "system"})
# The parts of the play, each a role of it, in its order.
PARTS = tuple(TABLE)

# The role variables the engine hands the play itself, never by its variables, each with why.
INTERNALS: Mapping[str, Internal] = MappingProxyType(
    {
        "common_user_password": Internal(
            "common",
            "the password sudo asks for with passwordless sudo off, the VMs' password (vm_password) of the fleet's"
            " store, which the play asks the run for (F24): no secret is ever in the play's variables",
        ),
    }
)

# §16.10
PLAY: Mapping[str, Source] = MappingProxyType(
    {
        "configure_wait_for_cloud_init": _row("configure_wait_for_cloud_init"),
        "system_cloud_init_drop_in": OWN,
        "system_install_helper": OWN,
    }
)

# Every name the system play's variables may hold, and no other: the play's own and each role variable of the table,
# the one list, written here once. guest/system.py's `variables` and layer1.run's hold refuse any other
# name: an extra variable outranks a play's vars, a task's vars, a set_fact and a register for every task, so a name of
# the play's own check, of a register or of a role's internals would turn them off.
NAMES: frozenset[str] = frozenset({*PLAY, *(name for role in TABLE.values() for name in role)})


# §16.10
KIND_VM = "vm"
KIND_MACHINE = "machine"
PROFILES: Mapping[str, Mapping[str, object]] = MappingProxyType(
    {
        KIND_VM: MappingProxyType({}),
        KIND_MACHINE: MappingProxyType(
            {
                "configure_wait_for_cloud_init": False,
                "system_cloud_init_drop_in": False,
                "system_install_helper": False,
                "common_manage_hostname": False,
                "vm_automation_user": "",
                "common_manage_user": False,
                "common_manage_sudo": False,
                "common_manage_timezone": False,
                "common_guest_agent": False,
                "common_harden_ssh": False,
                "common_apt_upgrade": False,
                "common_apt_keep_downloads": True,
                "common_masked_units": (),
                "dev_tools_keep_existing": True,
                "dev_tools_docker_group": False,
            }
        ),
    }
)
# §16.10
FIXED = frozenset({"vm_user", "vm_automation_user"})
# §16.10
NEVER_LAID = MappingProxyType(
    {"vm_ssh_public_keys": "whose default is this computer's key, which a profile would take away without a word"}
)


class Refused(ValueError):
    """Settings, a machine, parts or a profile the play's variables are not made from, said by what is wrong: nothing
    was made."""


def made_here(name: str) -> str | None:
    """Why a name the settings may not hold is made here, never set, said after its name; None for one they may: a row
    of its own name, an option of a role passed through, or a name no role of the play reads."""
    for role in TABLE.values():
        source = role.get(name)
        if source is None:
            continue
        if source.kind == MACHINE:
            return "is the machine's own name, which the play is given as the machine's: it is never set"
        if source.kind == TAKEN:
            return "is the run's own, true at a controller's configure of a VM it took: it is never set"
        if source.kind == SETTING and source.setting != name:
            return f"is made from {source.setting}, a setting of its own: set {source.setting} instead"
        if source.kind == CHOSEN:
            return f"is made from {source.setting}, a setting of its own: set {source.setting} instead"
        return None
    if name in INTERNALS:
        return f"is the engine's own, never set: {INTERNALS[name].why}"
    return None


def _settings(settings: object) -> Mapping[str, Value]:
    """The settings held: a mapping of names to values, each with the layer that set it, and none a variable made
    here."""
    if not isinstance(settings, Mapping):
        raise Refused("the settings are a mapping of names to their values, as fleet/overrides.py's resolve gives them")
    for name, value in settings.items():
        why = made_here(name) if isinstance(name, str) else None
        if why is not None:
            raise Refused(f"{name} {why}")
        if not (hasattr(value, "value") and isinstance(getattr(value, "layer", None), str)):
            raise Refused(
                "each setting's value comes with the layer that set it, as fleet/overrides.py's resolve gives one"
            )
    return settings


def _target(target: object) -> str:
    """The machine's name a person chose: one VM name, never several."""
    if not isinstance(target, str) or "," in target or not patterns.full("vm_name", target):
        raise Refused("a machine's name is one VM name: letters, digits, dots, underscores and hyphens")
    return target


def _parts(parts: object) -> tuple[str, ...]:
    """The parts asked for, each a role of the play, once, in the play's order."""
    if isinstance(parts, (str, bytes)) or not isinstance(parts, Sequence):
        raise Refused("the parts asked for are a list of the play's parts")
    if not all(isinstance(part, str) and part in TABLE for part in parts) or len(set(parts)) != len(parts):
        raise Refused(f"each part asked for is one of the play's, once: {', '.join(PARTS)}")
    return tuple(part for part in PARTS if part in parts)


def _laid() -> frozenset[str]:
    """The names a profile may lay: each setting the play's variables are made from, and each option of the play and
    its roles."""
    sources = [*PLAY.values(), *(source for role in TABLE.values() for source in role.values())]
    options = {name for role in (PLAY, *TABLE.values()) for name, source in role.items() if source.kind == OPTION}
    return frozenset(
        {source.setting for source in sources if source.kind in (SETTING, CHOSEN) and source.setting is not None}
        | options
    )


def _profile(profile: object) -> Mapping[str, object]:
    """A profile held: a mapping of names a profile may lay to their values."""
    if not isinstance(profile, Mapping):
        raise Refused("a profile is a mapping of settings and options to their values")
    allowed = _laid()
    for name in profile:
        if name in NEVER_LAID:
            raise Refused(f"a profile never lays {name}, {NEVER_LAID[name]}")
    if not all(isinstance(name, str) and name in allowed for name in profile):
        raise Refused(
            "a profile lays a setting the play's variables are made from, or an option of its roles: no other"
        )
    return profile


def role_variables(
    settings: Mapping[str, Value],
    target: str,
    parts: Sequence[str],
    profile: Mapping[str, object] = MappingProxyType({}),
    taken: bool = False,
) -> dict[str, object]:
    """The play's variables for the machine named target: its own, then each variable of the roles of parts, as TABLE
    makes them from settings (fleet/overrides.py's resolve), profile laid over every value but one given for the run
    (and over that too for FIXED), taken as automation takes it. Each value a copy; Refused, before anything is made, as
    the module says."""
    held = _settings(settings)
    name = _target(target)
    roles = _parts(parts)
    laid = _profile(profile)

    def setting(row: str, variable: str) -> object:
        if row not in held:
            raise Refused(
                f"the settings hold no value of {row}, which {variable} is made from: give fleet/overrides.py's resolve"
            )
        if row in laid and (held[row].layer != RUN or row in FIXED):
            return laid[row]
        return held[row].value

    made: dict[str, object] = {}
    for variable, source in PLAY.items():
        if source.kind == SETTING:
            made[variable] = setting(str(source.setting), variable)
        elif variable in laid:
            made[variable] = laid[variable]
    for role in roles:
        for variable, source in TABLE[role].items():
            if source.kind == SETTING:
                made[variable] = setting(str(source.setting), variable)
            elif source.kind == CHOSEN:
                made[variable] = setting(str(source.setting), variable) == source.chosen
            elif source.kind == MACHINE:
                made[variable] = name
            elif source.kind == TAKEN:
                if taken and made.get("common_automation_user"):
                    made[variable] = True
            elif variable in laid and (variable not in held or held[variable].layer != RUN):
                made[variable] = laid[variable]
            elif variable in held:
                made[variable] = held[variable].value
    account, user = made.get("common_automation_user"), made.get("common_user")
    automation(account, user, made.get("common_user_passwordless_sudo"), taken)
    return copy.deepcopy(made)


# §16.10
SAME = "vm_automation_user names vm_user's account: the automation account is another, or none"
SYSTEM = (
    "vm_automation_user names {account}, which is no account the automation account may be: root, an account the"
    " Ubuntu or Debian image has for itself and a name starting with _ or systemd- are refused, since cloud-init would"
    ' make it root without a password. Name another, or set vm_automation_user to ""'
)
SUDO_OFF = (
    "vm_automation_user is refused while common_user_passwordless_sudo is false: the automation account is root without"
    ' a password and holds the person\'s keys, which would undo it. Set vm_automation_user to "", and make again a VM'
    " that was made with the account; or keep the account and set common_user_passwordless_sudo true"
)
MOVED = (
    "{name} was made with {had}, and vm_automation_user names {now}: a VM keeps the account it was made with, so set"
    " vm_automation_user to {keep} for it, or make {name} again"
)


def automation(account: object, user: object, passwordless: object, taken: bool = False) -> str:
    """The automation account vm_automation_user names, "" for none (§16.10); Refused where it is vm_user's, one the
    base image has for itself, or while common_user_passwordless_sudo is false unless taken: the controller's configure
    of a machine it took, whose automation account holds the fleet key alone (card L19c, §16.11)."""
    if not account:
        return ""
    if account == user:
        raise Refused(SAME)
    if not re.fullmatch(patterns.AUTOMATION, str(account)):
        raise Refused(SYSTEM.format(account=account))
    if passwordless is False and taken is not True:
        raise Refused(SUDO_OFF)
    return str(account)


def moved(name: str, had: str, now: str) -> str:
    """Why a run on the VM name is refused where its record's automation account (had) is not the setting's (now):
    "" where they are one."""
    if had == now:
        return ""
    return MOVED.format(
        name=name,
        had=f"the automation account {had}" if had else "no automation account",
        now=now or "none",
        keep=had or '""',
    )


def profile(kind: str, account: str | None = None, own: frozenset[str] = frozenset()) -> dict[str, object]:
    """What a kind of machine lays over a person's settings (role_variables' profile): PROFILES' for kind less own, the
    options set for that one machine (fleet/overrides.py's listed_own), and for a machine its own account as vm_user. A
    copy; Refused, naming it, for a kind PROFILES has not, and for an account given for a VM or not an account's name
    (schema/patterns.py's account) for a machine."""
    if not isinstance(kind, str) or kind not in PROFILES:
        raise Refused(f"a kind of machine is one of {', '.join(PROFILES)}")
    laid = {
        name: list(value) if isinstance(value, tuple) else value
        for name, value in PROFILES[kind].items()
        if name not in own
    }
    if kind == KIND_VM:
        if account is not None:
            raise Refused("a VM's account is vm_user's, never its profile's")
        return laid
    if not isinstance(account, str) or not patterns.full("account", account):
        raise Refused(f"a machine's account is its own, {patterns.PATTERNS['account'].words}")
    return {"vm_user": account, **laid}
