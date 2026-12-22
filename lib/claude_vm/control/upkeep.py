"""A controller's upkeep (§16.11): its firewall, one nftables table of its own and the unit that loads it; the weekly
patch of its Python, a timer and the one-shot unit that runs the updater's patch; needrestart's one line; and
unattended-upgrades with no automatic reboot. Each is the text the controller's role writes at names.py's path."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

from claude_vm.control import names
from claude_vm.control.updater.updater import PATCH

LOOPBACK: Final = "lo"
TAILNET: Final = "tailscale0"
WIREGUARD: Final = 41641
SSH: Final = 22
HTTPS: Final = 443
NEIGHBOURS: Final = ("nd-neighbor-solicit", "nd-neighbor-advert")
ROUTERS: Final = ("nd-router-advert", "mld-listener-query")
NFT: Final = "/usr/sbin/nft"
PYTHON: Final = "/usr/bin/python3"
INTERFACE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}\Z")
UNATTENDED: Final = (
    'APT::Periodic::Update-Package-Lists "1";\n'
    'APT::Periodic::Unattended-Upgrade "1";\n'
    'Unattended-Upgrade::Automatic-Reboot "false";\n'
)


class Refused(ValueError):
    """An interface the table cannot name, said in one sentence."""


def table(bridge: str, owner: str | None = None, own: bool = False) -> str:
    """The firewall's one file: names.TABLE declared, deleted and defined in one transaction. Input dropped but for
    loopback, established and related traffic, SSH and echo on the tailnet and owner (the owner's interface, if any),
    NEIGHBOURS everywhere, and ROUTERS and WireGuard's port on all but bridge; where own (control --on), HTTPS alone
    dropped from all but the tailnet and owner. Refused where bridge or owner is not an interface's name, or taken."""
    answering = [TAILNET, *([] if owner is None else [owner])]
    for interface in (bridge, *answering[1:]):
        if not INTERFACE.match(interface):
            raise Refused("An interface's name is 1 to 15 letters, digits, dots, dashes or underscores.")
        if interface in (LOOPBACK, TAILNET):
            raise Refused(f"{interface} is no interface the owner or the agents' bridge can name.")
    if owner == bridge:
        raise Refused("The owner's interface cannot be the agents' bridge, where nothing answers.")
    if own:
        return _own_table(answering)
    rules = ["ct state established,related accept", f'iifname "{LOOPBACK}" accept']
    for interface in answering:
        rules += [f'iifname "{interface}" tcp dport {SSH} accept']
        rules += [f'iifname "{interface}" {kind} type echo-request accept' for kind in ("icmp", "icmpv6")]
    rules += [f"icmpv6 type {{ {', '.join(NEIGHBOURS)} }} accept"]
    rules += [f'iifname != "{bridge}" icmpv6 type {{ {", ".join(ROUTERS)} }} accept']
    rules += [f'iifname != "{bridge}" udp dport {WIREGUARD} accept']
    body = "".join(f"    {rule}\n" for rule in rules)
    return (
        f"table inet {names.TABLE}\n"
        f"delete table inet {names.TABLE}\n"
        f"table inet {names.TABLE} {{\n"
        "  chain input {\n"
        "    type filter hook input priority filter; policy drop;\n"
        f"{body}"
        "  }\n"
        "}\n"
    )


def _own_table(answering: list[str]) -> str:
    rules = [f'iifname "{interface}" tcp dport {HTTPS} accept' for interface in answering]
    body = "".join(f"    {rule}\n" for rule in (*rules, f"tcp dport {HTTPS} drop"))
    return (
        f"table inet {names.TABLE}\n"
        f"delete table inet {names.TABLE}\n"
        f"table inet {names.TABLE} {{\n"
        "  chain input {\n"
        "    type filter hook input priority filter; policy accept;\n"
        f"{body}"
        "  }\n"
        "}\n"
    )


def units(program: str) -> Mapping[str, str]:
    """The upkeep's units by name: the firewall's, loading names.FIREWALL checked first and deleting only its own table
    on stop; and the weekly timer with its one-shot unit, which runs program, the updater's, with PATCH."""
    check = f"{NFT} -c -f {names.FIREWALL}"
    load = f"{NFT} -f {names.FIREWALL}"
    return {
        names.FIREWALL_UNIT: (
            "[Unit]\n"
            "Description=The controller's firewall, one nftables table of its own\n"
            "DefaultDependencies=no\n"
            "Before=network-pre.target shutdown.target\n"
            "Wants=network-pre.target\n"
            "Conflicts=shutdown.target\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            "RemainAfterExit=yes\n"
            f"ExecStartPre={check}\n"
            f"ExecStart={load}\n"
            f"ExecReload={check}\n"
            f"ExecReload={load}\n"
            f"ExecStop={NFT} delete table inet {names.TABLE}\n\n"
            "[Install]\n"
            "WantedBy=sysinit.target\n"
        ),
        names.PATCH_TIMER: (
            "[Unit]\n"
            "Description=The weekly patch of the controller's Python\n\n"
            "[Timer]\n"
            "OnCalendar=weekly\n"
            "RandomizedDelaySec=6h\n"
            "Persistent=true\n\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        ),
        names.PATCH_UNIT: (
            "[Unit]\n"
            "Description=The patch of the controller's Python, once no job runs\n"
            "Wants=network-online.target\n"
            "After=network-online.target\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            "Environment=UV_PYTHON_INSTALL_BIN=0\n"
            f"ExecStart={PYTHON} -I -S {program} {PATCH}\n"
        ),
    }


def needrestart() -> str:
    """names.NEEDRESTART's text: needrestart's one line, which leaves every unit of the product to the product."""
    return f"{names.NEEDRESTART_OVERRIDE}\n"
