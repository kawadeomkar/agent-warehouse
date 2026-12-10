"""The choices a checkout makes once - the editor, the VPN and the route to the VMs: each a setting naming one member of
a list (lib/claude_vm/catalogue.py, docs/architecture/custom-code.md §7.11).

Every place that knows a choice's members says the same: the settings table's choices (fleet/registry.py), the core's
CHOICES, and each list's own module - the editors' rows aw status hands (cli/status_inputs.py's EDITORS), the VPNs'
families (vpn/registry.py's FAMILIES) and the routes (route.py's ROUTES). A VPN's role is the one configure imports by
name. Rows parse in their order and a value that is no member is refused, naming them. Tailscale is off unless chosen,
and its role reads what the vpn setting decided, never tailscale_enabled. 2.x's settings tool, tools/check settings
and the inventory defaults these were held against went with K27.
"""

from __future__ import annotations

import json

import pytest
import yaml
from harness import REPO

from claude_vm import catalogue, route
from claude_vm.cli import status_inputs
from claude_vm.fleet import registry
from claude_vm.vpn import registry as vpns

# Each list CHOICES names, by the module that holds its members now.
MEMBERS = {
    "claude_editors": tuple(status_inputs.EDITORS),
    "claude_vpns": tuple(vpns.FAMILIES),
    "claude_vm_ssh_routes": route.ROUTES,
}


def test_every_place_that_knows_a_choice_s_members_says_the_same():
    assert {members for members, _ in catalogue.CHOICES.values()} == set(MEMBERS)
    for setting, (members, values) in catalogue.CHOICES.items():
        row = registry.row(setting)
        assert sorted(row.choices) == sorted({*MEMBERS[members], *values}), setting
        assert row.default in row.choices, setting


def test_each_vpn_s_role_is_its_family_s_which_the_system_play_imports_by_name():
    imported = json.dumps(yaml.safe_load((REPO / "playbooks" / "system.yml").read_text()))
    for family in vpns.FAMILIES:
        assert (REPO / "roles" / family / "tasks" / "system.yml").is_file()
        # A literal name, so that the role's tag reaches every task of it (--tags <role>).
        assert json.dumps({"name": family, "tasks_from": "system"}) in imported, family


def test_rows_parse_in_their_order_and_a_value_that_is_no_member_is_refused_naming_them():
    given = {"tailscale": {"name": "Tailscale"}, "other": {"name": "Other"}}
    rows = catalogue.rows_from(given, "claude_vpns", lambda key, row: (key, row["name"]))
    assert list(rows) == ["tailscale", "other"]
    assert catalogue.pick("tailscale", rows, "a VPN")[1] == "Tailscale"
    with pytest.raises(ValueError, match=r"^openvpn is not a VPN: other, tailscale$"):
        catalogue.pick("openvpn", rows, "a VPN")
    with pytest.raises(ValueError, match="not a mapping of rows"):
        catalogue.rows_from({"tailscale": "Tailscale"}, "claude_vpns", lambda key, row: row)


# ------------------------------------------------------------------------- the vpn setting's role ---
def test_tailscale_is_off_unless_chosen_wherever_the_default_is_said():
    # The role's own default, and every spec that says it: a fallback that said on would turn it on wherever the
    # role runs without the engine's variables.
    role = REPO / "roles" / "tailscale"
    assert yaml.safe_load((role / "defaults" / "main.yml").read_text())["tailscale_wanted"] is False
    specs = yaml.safe_load((role / "meta" / "argument_specs.yml").read_text())["argument_specs"]
    said = [
        spec["options"]["tailscale_wanted"].get("default", False)
        for spec in specs.values()
        if "tailscale_wanted" in spec["options"]
    ]
    assert said and set(said) == {False}
    for path in (REPO / "playbooks").rglob("*.yml"):
        assert "tailscale_wanted | default(true)" not in path.read_text(), path


def test_the_tailscale_role_reads_what_the_vpn_setting_decided_never_tailscale_enabled():
    role = REPO / "roles" / "tailscale"
    for path in [*(role / "tasks").glob("*.yml"), role / "vars" / "main.yml"]:
        assert "tailscale_enabled" not in path.read_text(), path
    # A playbook reads the role's input, or tailscale_enabled only as its fallback where the engine's variables are not
    # given (the harnesses), as the role's own default does.
    for path in [*(REPO / "playbooks").rglob("*.yml"), *(REPO / "playbooks").rglob("*.j2")]:
        for number, line in enumerate(path.read_text().splitlines(), 1):
            code = line.split("#", 1)[0] if path.suffix == ".yml" else line
            if "tailscale_enabled" in code:
                assert "tailscale_wanted | default(tailscale_enabled" in code or "claude_vpn_key | default(" in code, (
                    f"{path}:{number}"
                )
