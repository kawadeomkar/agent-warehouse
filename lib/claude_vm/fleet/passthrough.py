"""The role options passed through: every typed option of the roles that no row of the settings table names, held to
its role's own meta/argument_specs.yml and handed to the role variable of the same name unchanged
(docs/architecture/engine/9-fleet.md §16.9).

A person may set such an option under the role's own name, as today's settings verb lets them: in the fleet's
settings.yml at its top level, one value for the whole fleet (home fleet, scope global), or for one run with --set.
fleet/overrides.py takes its name where it takes a row's. No row is made for it and no fate is entered for it by hand:
the role's spec is the one source of its type, its choices and its description, and an option set nowhere is no
value here, so the role's own default applies where the role runs. Where layer 1 runs the option's role, the value is
handed to the role variable of the same name; where a role's work moved into layer 2 or into the engine, the step
that took it reads the option by its name.

`options()` returns every option of the roles whose name is no row's, with its role, the entry point that first lists
it, the spec's type, choices, list elements, no_log and description, and `refused`: None for one passed through, else
why it is no setting, as 2.x's settings tool refused it, in the words a refusal says after its name: one a row's
setting reaches is set through that row alone; one whose spec takes any value has no
type to hold a value to; one the spec marks no_log, or that a name the vault holds reaches, is the vault's; one made
from the machine's name is each machine's own; one a run sets for itself (`BY_A_RUN`); and `LEFT_OUT`, each with its
reason. So a role's every option is listed beside its rows by the settings verb. `refusal(name)` says the same why by
name, and `default(option)` gives the role's own default, which applies where the option is set nowhere. `typed(option,
text)` holds typed text to the option's spec as overrides.typed holds text to a row: its type, its choices, the
elements of a list, no expression and no control character; a path is one on the machine the role runs on, kept as
typed, never made this computer's. `row(name)` is the row overrides.py reads an option passed through by. An option
`TEXT` names, whose value is text of several lines by what it is (a whole CLAUDE.md), is read by a
row of type text: line breaks and no other control character, kept in the fleet's settings.yml as YAML's block holds
it, and never typed.

Which setting reaches which role variable is the guest's own table of the system play's (guest/wiring.py's `TABLE`,
its machine's name and the internal it hands the play itself), and `REACHED` and `THE_VAULT_S` for the role variables
beyond the play's, as layer 2 and the engine read them by name. The roles' own files are read here: each role's
meta/argument_specs.yml and defaults/main.yml, each parsed once for the table. Standard library, the table and the
guest's table at import.
"""

from __future__ import annotations

import functools
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from claude_vm.fleet import registry
from claude_vm.fleet.registry import Row
from claude_vm.guest import wiring as guest

ROOT = Path(__file__).resolve().parents[3]

# Each type a role's spec gives an option, as the row overrides.py holds its value to. A path is one on the machine
# the role runs on, so it is held as one line of text and kept as typed: the table's path is this computer's, whose ~
# would be made this computer's home. A list is of strings, the one kind of list the roles take.
ROW_TYPES = MappingProxyType(
    {"bool": "bool", "int": "int", "str": "str", "path": "str", "list": "list[str]", "dict": "dict"}
)
# The options whose value is text of several lines by what it is, each with why: a string of the spec read by a row of
# type text, which may hold line breaks and no other control character, kept in the fleet's settings.yml as YAML's
# block holds it and never typed (fleet/overrides.py). Every other string is one line.
TEXT = MappingProxyType(
    {
        "claude_code_global_instructions": "a whole CLAUDE.md, the instructions Claude Code applies in every project",
    }
)
# The entry point a role runs by default, which comes first where an option is listed by several.
MAIN = "main"
# A name the vault held started so before the cutover, which the settings verb still refuses as the vault's.
VAULT_NAME = "vault_"
# §16.9
REACHED: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "git_user_email": ("github_projects_git_user_email",),
        "git_user_name": ("github_projects_git_user_name",),
        "github_auth": ("github_projects_auth",),
        "github_auth_method": ("github_projects_auth_method",),
        "github_login_scopes": ("github_projects_login_scopes",),
        "github_projects": ("github_projects_include",),
        "github_username": ("github_projects_username",),
        "login_desktop": (
            *("claude_code_login_desktop", "claude_code_login_redirect", "github_projects_login_desktop"),
            "tailscale_login_desktop",
        ),
        "vm_projects_dir": ("claude_code_remote_control_dir", "github_projects_dir"),
        "vm_user": ("claude_code_user", "github_projects_user"),
    }
)
# §16.9
THE_VAULT_S: Mapping[str, str] = MappingProxyType(
    {
        "claude_code_anthropic_api_key": "anthropic_api_key",
        "github_projects_token": "github_token",
        "tailscale_api_token": "tailscale_api_token",
        "tailscale_auth_key": "tailscale_auth_key",
        "tailscale_oauth_client_secret": "tailscale_oauth_client_secret",
        "common_user_password": "vm_password",
    }
)
# §16.9
MACHINE_S = frozenset({"claude_code_remote_control_name"})

# Why an option is no setting, as a refusal says it after the option's name. THROUGH names the row.
THROUGH = "is set through {row}, a setting of its own: set {row} instead"
SECRET = "is a secret, which the vault holds: it is no setting"
PER_MACHINE = "is made from each machine's own name: one setting would give every machine the same"
SET_BY_A_RUN = "is set by a run for itself: it is no setting"
ANY_VALUE = "takes any value, which no type holds: it is no setting"

# The options a run sets for itself, as 2.x's settings tool found them in its playbooks and recipes: each
# sign-in's follow-up, question and whether a person is at the screen, a node's join that Proxmox recorded, and the
# other VMs a release reads.
BY_A_RUN = frozenset(
    {
        "claude_code_sign_in_follows",
        "claude_code_login_interactive",
        "github_projects_sign_in_follows",
        "github_projects_login_interactive",
        "github_projects_login_ask",
        "github_projects_login_role_follows",
        "tailscale_joined_before",
        "tailscale_sign_in_follows",
        "tailscale_login_interactive",
        "tailscale_login_ask",
        "tailscale_release_other_vms",
    }
)

# Why an option of the sign-ins' and the VPN's roles is no setting: each line that names a machine names its host as the
# printer of a command writes it, and how a machine is reached is the route's, which the SSH runner takes.
HOST_FLAG = "is set by the run: a line that names a machine names its host as the printer of a command writes it"
SSH_VIA = "is set by the run: how a machine is reached is the route's, which the SSH runner takes"
# The options left out by name, each with why, as a refusal says it after the name: the two the run sets from vpn,
# the one setting that chooses the VPN, and the one that names vpn in its messages; a secret; what each machine's
# record keeps (its own repositories, whether its Tailscale had a login); and the lines that name a machine's host and
# the route to it, the run's. tests/unit/test_aw_fleet_passthrough.py fails on an option passed through that
# a role or a play sets for itself, by each road its scan reads, and on a road it cannot read or an
# include it does not follow.
LEFT_OUT = MappingProxyType(
    {
        "tailscale_enabled": "is set by the run from vpn, the setting that chooses the VPN",
        "tailscale_oauth_client_id": SECRET,
        "tailscale_wanted": "is set by the run from vpn, the setting that chooses the VPN",
        "tailscale_off_setting": "is set by the run: the setting its messages name is vpn, which chooses the VPN",
        "github_projects_vm_repos": "is each machine's own: its record keeps the repositories deploy's --repos gave it",
        "tailscale_joined_tag": "is each machine's own: its record keeps whether its Tailscale had a login",
        "claude_code_host_flag": HOST_FLAG,
        "github_projects_host_flag": HOST_FLAG,
        "tailscale_host_flag": HOST_FLAG,
        "claude_code_ssh_via": SSH_VIA,
        "github_projects_ssh_via": SSH_VIA,
    }
)


@dataclass(frozen=True)
class Option:
    """A typed option of a role that no row names: its name; its role; the entry point that first lists it, main
    first; the spec's type, choices and list elements; whether the spec marks it no_log; the spec's description, made
    one line; and refused, None where it is passed through, else why it is no setting, said after its name."""

    name: str
    role: str
    entry_point: str
    type: str
    choices: tuple[str, ...]
    elements: str | None
    no_log: bool
    description: str
    refused: str | None
    # The row's setting it is set through, where it is refused THROUGH that row.
    through: str | None = None


@dataclass(frozen=True)
class _Table:
    options: tuple[Option, ...]
    by_name: Mapping[str, Option]
    refusals: Mapping[str, str]
    rows: Mapping[str, Row]
    defaults: Mapping[str, object]
    described: Mapping[str, str]
    # Each variable of a role's spec, row or not, with its role; and every name a role's defaults/main.yml holds.
    owners: Mapping[str, str]
    defaulted: frozenset[str]


def roles() -> list[str]:
    """Every role with a meta/argument_specs.yml, by name."""
    return sorted(p.parent.parent.name for p in (ROOT / "roles").glob("*/meta/argument_specs.yml"))


def _load(text: str) -> Any:
    """text as YAML's safe loader reads it: libyaml's where PyYAML was built with it, the same values several times
    faster, else PyYAML's own."""
    import yaml

    return yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


def argument_specs() -> dict[str, dict[str, Any]]:
    """Each role's meta/argument_specs.yml, parsed once: its entry points, by role, as the file has them."""
    return {
        role: _load((ROOT / "roles" / role / "meta" / "argument_specs.yml").read_text())["argument_specs"]
        for role in roles()
    }


def specs(read: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """Every role variable's argument_specs entry, by role: the main entry point's wins. read is argument_specs()'s,
    given by a caller that reads the entry points too, so that each file is parsed once."""
    out: dict[str, dict[str, Any]] = {}
    for role, entry_points in (argument_specs() if read is None else read).items():
        merged: dict[str, Any] = {}
        for _, spec in sorted(entry_points.items(), key=lambda kv: kv[0] != MAIN):
            for var, details in ((spec or {}).get("options") or {}).items():
                merged.setdefault(var, details or {})
        out[role] = merged
    return out


def role_defaults() -> dict[str, Any]:
    """Every role's defaults/main.yml, merged in the roles' order: the value each names has where nothing sets it."""
    found: dict[str, Any] = {}
    for path in sorted((ROOT / "roles").glob("*/defaults/main.yml")):
        found.update(_load(path.read_text()) or {})
    return found


def reached(name: str) -> tuple[str, ...]:
    """The role variables a row's setting reaches, the play's (guest/wiring.py's TABLE: those it sets, and those a
    choice of it makes) first, then REACHED's."""
    play = tuple(
        variable
        for role in guest.TABLE.values()
        for variable, source in role.items()
        if source.kind in (guest.SETTING, guest.CHOSEN) and source.setting == name and variable != name
    )
    return play + REACHED.get(name, ())


def _entry_points(read: Mapping[str, Mapping[str, Any] | None]) -> dict[str, str]:
    """Each option of a role's spec, as argument_specs read it, with the first entry point that lists it, main
    first, as specs merges them."""
    found: dict[str, str] = {}
    for entry_point, spec in sorted(read.items(), key=lambda item: item[0] != MAIN):
        for name in (spec or {}).get("options") or {}:
            found.setdefault(name, entry_point)
    return found


def _one_line(description: object) -> str:
    if isinstance(description, list):
        return " ".join(" ".join(str(each).split()) for each in description)
    return " ".join(str(description or "").split())


def _row_type(name: str, spec: Mapping[str, object]) -> str:
    """The row's type of a spec, or ValueError for a kind no row holds, a list of anything but strings and choices of
    anything but a string among them: a new kind of option needs its rule here before it is passed through. One TEXT
    names is a text, and its spec's type must be a string with no choices."""
    kind = spec.get("type", "str")
    if name in TEXT:
        if kind != "str" or spec.get("choices"):
            raise ValueError(f"{name} is text of several lines, which only a string with no choices holds")
        return "text"
    if kind == "list" and spec.get("elements") != "str":
        raise ValueError(f"{name} is a list of {spec.get('elements')}, which no row holds a value of")
    if kind not in ROW_TYPES:
        raise ValueError(f"{name} is of type {kind}, which no row holds a value of")
    if spec.get("choices") and kind != "str":
        raise ValueError(f"{name} has choices of type {kind}, which no row holds a value to")
    return ROW_TYPES[str(kind)]


@functools.cache
def _table() -> _Table:
    """Every option of the roles, sorted out once: the ones a row names, the ones passed through, the ones refused."""
    read = argument_specs()
    every = specs(read)
    defaults = role_defaults()
    rows = registry.rows()
    reached_by_a_row: dict[str, str] = {}
    for each in rows:
        for variable in reached(each.name):
            reached_by_a_row.setdefault(variable, each.name)
    the_vault_s = {*THE_VAULT_S, *guest.INTERNALS}
    per_machine = MACHINE_S | {
        variable for role in guest.TABLE.values() for variable, source in role.items() if source.kind == guest.MACHINE
    }
    row_names = {each.name for each in rows}
    options: list[Option] = []
    refusals: dict[str, str] = {}
    made: dict[str, Row] = {}
    for role in read:
        entry_points = _entry_points(read[role])
        for name, spec in every[role].items():
            if name in row_names:
                continue
            no_log = bool(spec.get("no_log"))
            if name in reached_by_a_row and name not in LEFT_OUT:
                refused: str | None = THROUGH.format(row=reached_by_a_row[name])
            elif spec.get("type") == "raw":
                refused = ANY_VALUE
            elif name in LEFT_OUT:
                refused = LEFT_OUT[name]
            elif no_log or name in the_vault_s:
                refused = SECRET
            elif name in per_machine:
                refused = PER_MACHINE
            elif name in BY_A_RUN:
                refused = SET_BY_A_RUN
            else:
                refused = None
            choices = tuple(str(each) for each in spec.get("choices") or ())
            elements = None if spec.get("elements") is None else str(spec["elements"])
            # The spec's own sentence for the option, what a person reads of it: no VM's description, and never sent.
            said = _one_line(spec.get("description"))
            through = reached_by_a_row[name] if name in reached_by_a_row and name not in LEFT_OUT else None
            option = Option(
                name,
                role,
                entry_points[name],
                str(spec.get("type", "str")),
                choices,
                elements,
                no_log,
                said,
                refused,
                through,
            )
            options.append(option)
            if refused is None:
                kind = _row_type(name, spec)
                made[name] = Row(name, kind, choices, None, "global", "fleet", role, said)
            else:
                refusals[name] = refused
    return _Table(
        options=tuple(options),
        by_name=MappingProxyType({each.name: each for each in options}),
        refusals=MappingProxyType(refusals),
        rows=MappingProxyType(made),
        defaults=MappingProxyType({each.name: defaults[each.name] for each in options if each.name in defaults}),
        described=MappingProxyType(
            {role: _one_line(((read[role] or {}).get(MAIN) or {}).get("short_description")) for role in read}
        ),
        owners=MappingProxyType({name: role for role in every for name in every[role]}),
        defaulted=frozenset(defaults),
    )


def role_of(variable: str) -> str | None:
    """The role whose spec lists the variable, a row's or an option's, or None for a variable no role takes."""
    return _table().owners.get(variable)


def defaulted(name: str) -> bool:
    """Whether a role's defaults/main.yml holds the name: a role's option, or one of its internals."""
    return name in _table().defaulted


def options() -> tuple[Option, ...]:
    """Every option of the roles that no row names, refused or passed through, by role and in its spec's order: what
    the settings verb lists of a role beside its rows. One a row's setting reaches is refused THROUGH that row, and one
    whose spec takes any value ANY_VALUE."""
    return _table().options


def described() -> Mapping[str, str]:
    """Each role, by its name, with its spec's short description, in the order the roles are read."""
    return _table().described


def default(option: Option) -> tuple[bool, object]:
    """The role's own default of option, as its defaults/main.yml holds it, which applies where the option is set
    nowhere: (True, the value), the text of an expression among them, or (False, None) where the role has none."""
    found = _table().defaults
    return (True, found[option.name]) if option.name in found else (False, None)


def option(name: str) -> Option:
    """The option of that name, refused or passed through; KeyError for a name that is no such option."""
    return _table().by_name[name]


def refusal(name: str) -> str | None:
    """Why a role's option is no setting, said after its name; None for one passed through, or a name that is no role's
    option a row does not have."""
    return _table().refusals.get(name)


def row(name: str) -> Row:
    """The row overrides.py reads an option passed through by: its spec's type and choices, no default (the role's own
    applies where it is set nowhere), scope global, home fleet, its role as its group and the spec's description.
    KeyError for any other name."""
    return _table().rows[name]


def typed(option: Option, text: str, *, environ: Mapping[str, str] | None = None) -> object:
    """text, as a person typed it, as the value option takes, held to its role's spec as overrides.typed holds text to
    a row; or overrides.Refused, which names the option and never says the value. One refused is refused for its
    reason."""
    from claude_vm.fleet import overrides

    if option.refused is not None:
        raise overrides.Refused(f"{option.name} {option.refused}")
    return overrides.typed(row(option.name), text, environ=environ)
