"""The kinds of host a checkout's hosts can be, as literal data: for each, the inventory group its hosts.yml fills, the
settings that are each host's own, the vault names of its secret, what init asks of a host and what aw host shows.
KINDS is the table of 2.x's inventory; FLEET_KINDS, beside it, the same kinds for the fleet of host folders (§16.9),
which the resolver, aw host, aw init and aw settings read and name no kind's setting themselves: a second kind is a row
here and its roles' entry points (docs/architecture/custom-code.md §7.14). Stdlib only."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from ..records import Checked

SETTING = r"[a-z][a-z0-9_]*"


@dataclass(frozen=True, slots=True, kw_only=True)
class Kind(Checked):
    """One kind of host."""

    key: str
    name: str  # as the person reads it
    group: str  # the inventory group a host of this kind is in, and the one its hosts.yml fills
    # Settings a host of this kind always sets in its own local.yml - init writes each, equal to the shared
    # value or not - and the resolver refuses a host without: each describes that one machine, and the shared one's
    # would otherwise fall through to it.
    always: tuple[str, ...]
    # Settings of one network or one machine: where the shared files set one and a host's do not, the run is refused,
    # naming the line to add - a shared static address on a second network is the silent case it closes.
    never_inherited: tuple[str, ...]
    # The vault's name for the secret a run reaches the host with: the first host's, in the shared vault, and every
    # other host's, in its own. Each is refused in the other's file.
    secret_shared: str
    secret_host: str
    # What the inventory defaults make from the run's host - where its API is, the secret it is sent - and no settings
    # file may set: one in the shared files would outrank that for every host, and send one host another's token. With
    # more than one host the resolver refuses each in every file a run reads.
    from_host: tuple[str, ...]
    # What aw host shows of each host beside its address: a column's heading and the setting it shows (always's).
    shown: tuple[tuple[str, str], ...]


KINDS: Final[Mapping[str, Kind]] = {
    "proxmox": Kind(
        key="proxmox",
        name="Proxmox VE",
        group="proxmox",
        always=(
            "proxmox_node",
            "proxmox_storage",
            "proxmox_bridge",
            "proxmox_api_user",
            "proxmox_api_token_id",
            "proxmox_api_port",
            "proxmox_validate_certs",
            "proxmox_template_vmid",
        ),
        never_inherited=(
            "vm_ipconfig",
            "vm_nameservers",
            "proxmox_template_custom",
            "claude_ssh_host_domain",
            "vm_ssh_route",
        ),
        secret_shared="vault_proxmox_api_token_secret",
        secret_host="vault_host_proxmox_api_token_secret",
        from_host=(
            "proxmox_api_host",
            "proxmox_api_token_secret",
            "proxmox_api_url",
            "proxmox_api_headers",
            "proxmox_api_module_defaults",
            # The certificate checking: the host's trust file beside its hosts.yml, and what is made of it.
            "proxmox_trust_file",
            "proxmox_trust_kept",
            "proxmox_api_validate",
            "proxmox_api_ca_path",
        ),
        shown=(("NODE", "proxmox_node"),),
    ),
}


# The same kinds for the engine's layout (§16.9), where every host is a folder of the fleet's files,
# fleet/hosts/<name>/, the first included, and a run reads no inventory. A host still sets its own node, storage and
# bridge for itself, in its own settings.yml, which init writes; it may set its template's ID there too, and where it
# does not, the table's default holds, as it did for 2.x's first host, since no shared file can supply one any more.
# Where its API is and the token it is reached with are fields of its host.yml, and its certificate is always checked,
# so neither is a setting here. A setting of one network or one machine is a row of scope host in the settings table,
# which the fleet's settings.yml and client.yml's top level may never hold (the overrides' reader refuses one there by
# name), so none is ever inherited. Nothing is made from the run's host that a file could set, and each host's secret is
# its own token in the one vault.
FLEET_KINDS: Final[Mapping[str, Kind]] = {
    "proxmox": Kind(
        key="proxmox",
        name="Proxmox VE",
        group="proxmox",
        always=("proxmox_node", "proxmox_storage", "proxmox_bridge"),
        never_inherited=(
            "vm_ipconfig",
            "vm_nameservers",
            "proxmox_template_custom",
            "claude_ssh_host_domain",
            "vm_ssh_route",
        ),
        secret_shared="token",
        secret_host="token",
        from_host=(),
        shown=(("NODE", "proxmox_node"),),
    ),
}
