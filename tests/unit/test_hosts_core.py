"""The wire every record of the hosts core (lib/claude_vm/hosts/model.py) leaves by (lib/claude_vm/wire.py): it names
the list host_list and refuses a field or a property named kind (docs/architecture/custom-code.md §7.14). How a run's
host is chosen is the fleet's (lib/claude_vm/fleet/hosts.py), held by tests/unit/test_aw_fleet_hosts.py."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from claude_vm import wire
from claude_vm.hosts.model import HostList


def test_to_wire_names_the_list_host_list_and_refuses_a_field_named_kind() -> None:
    assert wire.to_wire(HostList(current_host=None, hosts=(), problem=""))["kind"] == "host_list"

    @dataclass(frozen=True)
    class Clash:
        kind: str

    with pytest.raises(TypeError, match="kind"):
        wire.to_wire(Clash(kind="proxmox"))

    # A property is sent as a key too, after the envelope, so one named kind would replace the document's unseen.
    @dataclass(frozen=True)
    class Derived:
        name: str

        @property
        def kind(self) -> str:
            return "proxmox"

    with pytest.raises(TypeError, match="property named kind"):
        wire.to_wire(Derived(name="pve"))
