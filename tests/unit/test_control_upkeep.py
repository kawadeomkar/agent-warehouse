"""A controller's upkeep (lib/claude_vm/control/upkeep.py; docs/architecture/engine/11-control.md §16.11).

The firewall is one table of the product's own in one file that declares, deletes and defines it, so a second load
replaces it where the table alone would add every rule again (X35's E1, E2), loaded by a unit of its own that checks the
file first and on stop deletes that table alone, never through nftables.service, whose start and stop flush every table,
Tailscale's too (E3). Input is dropped but for loopback, established and related traffic (ICMP's errors), SSH and echo
on the tailnet and the interface the owner names, IPv6's neighbour messages everywhere, and router advertisements,
listener queries and WireGuard's port on all but the agents' bridge: nothing answers there, no timestamp nor listener
report either (the coordinator's ruling on X35's B4; review 465's H1). The weekly patch is a timer and a one-shot unit
that runs the updater's patch with uv writing no link outside its folder (X20's F); needrestart's one line leaves every
unit of the product alone (X20's H); unattended-upgrades never reboots. The lane runs no `nft` unprivileged (it needs
CAP_NET_ADMIN), so the table is held by its text here, and by nft in L17's scenario and its unit's own ExecStartPre=.
"""

from __future__ import annotations

import re
import shutil
import string
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from claude_vm.control import names, upkeep
from claude_vm.control.updater import updater

PROGRAM = "/usr/lib/agent-warehouse/updater/updater.py"
WITH_OWNER = """table inet agent_warehouse
delete table inet agent_warehouse
table inet agent_warehouse {
  chain input {
    type filter hook input priority filter; policy drop;
    ct state established,related accept
    iifname "lo" accept
    iifname "tailscale0" tcp dport 22 accept
    iifname "tailscale0" icmp type echo-request accept
    iifname "tailscale0" icmpv6 type echo-request accept
    iifname "eth0" tcp dport 22 accept
    iifname "eth0" icmp type echo-request accept
    iifname "eth0" icmpv6 type echo-request accept
    icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert } accept
    iifname != "agents0" icmpv6 type { nd-router-advert, mld-listener-query } accept
    iifname != "agents0" udp dport 41641 accept
  }
}
"""


def test_the_table_answers_on_the_tailnet_and_the_owner_s_interface_alone_and_replaces_itself() -> None:
    """X35's draft with the owner's line, as one transaction that replaces the table, and the ruling's narrowings: echo
    only where SSH is answered; of ICMP's other types, IPv6's neighbours alone everywhere, router advertisements and
    listener queries and WireGuard's port on every interface but the agents' bridge (review 465's H1)."""
    for text, wanted in (
        (upkeep.table("agents0", "eth0"), WITH_OWNER),
        (
            upkeep.table("agents0"),
            "".join(line for line in WITH_OWNER.splitlines(keepends=True) if '"eth0"' not in line),
        ),
    ):
        lines = text.splitlines()
        assert lines[:5] == [
            f"table inet {names.TABLE}",
            f"delete table inet {names.TABLE}",
            f"table inet {names.TABLE} {{",
            "  chain input {",
            "    type filter hook input priority filter; policy drop;",
        ]
        assert lines[-2:] == ["  }", "}"]
        assert "flush" not in text
        accepts = {line.strip() for line in wanted.splitlines() if line.strip().endswith(" accept")}
        assert {line.strip() for line in lines[5:-2]} == accepts


@pytest.mark.parametrize(
    ("bridge", "owner", "said"),
    [
        ("lo", None, "lo is no interface the owner or the agents' bridge can name."),
        ("agents0", "tailscale0", "tailscale0 is no interface the owner or the agents' bridge can name."),
        ("agents0", "agents0", "The owner's interface cannot be the agents' bridge, where nothing answers."),
        ('eth0" accept', None, "An interface's name is 1 to 15 letters, digits, dots, dashes or underscores."),
    ],
)
def test_an_interface_the_table_cannot_name_is_refused(bridge: str, owner: str | None, said: str) -> None:
    with pytest.raises(upkeep.Refused) as refused:
        upkeep.table(bridge, owner)
    assert str(refused.value) == said


INTERFACES = st.text(alphabet=string.ascii_letters + string.digits + '_.-" ;{}\n\t#', max_size=18) | st.sampled_from(
    ["lo", "tailscale0", "eth0", "agents0", "-eth0", ".x", "_x", "x" * 15, "x" * 16]
)
NAME_FORM = "An interface's name is 1 to 15 letters, digits, dots, dashes or underscores."


def _refusal(bridge: str, owner: str | None) -> str | None:
    """What table(bridge, owner) is refused with, written out here: a name not of a letter or digit then up to 14
    letters, digits, dots, dashes or underscores, then loopback or the tailnet, each the bridge's first, then the
    owner's the bridge's; None where it is written."""
    for interface in (bridge, *([] if owner is None else [owner])):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}", interface, re.ASCII):
            return NAME_FORM
        if interface in ("lo", "tailscale0"):
            return f"{interface} is no interface the owner or the agents' bridge can name."
    return "The owner's interface cannot be the agents' bridge, where nothing answers." if owner == bridge else None


@given(bridge=INTERFACES, owner=st.none() | INTERFACES)
@example(bridge="agents0", owner="a" * 16)
@example(bridge="", owner=None)
@example(bridge="-eth0", owner=None)
@example(bridge="agents0", owner=".x")
@example(bridge="agents0", owner="eth0")
@example(bridge="x" * 15, owner=None)
def test_a_name_the_table_refuses_never_reaches_it(bridge: str, owner: str | None) -> None:
    """P10: table(bridge, owner) is written exactly where each name is a letter or digit then up to 14 letters, digits,
    dots, dashes or underscores, neither loopback nor the tailnet, the owner's not the bridge, and refused with
    _refusal's sentence otherwise; each interface it names is then one of loopback, the tailnet, the bridge and the
    owner, each rule on a line of its own."""
    said = _refusal(bridge, owner)
    if said is not None:
        with pytest.raises(upkeep.Refused) as refused:
            upkeep.table(bridge, owner)
        assert str(refused.value) == said
        return
    text = upkeep.table(bridge, owner)
    given = [bridge, *([] if owner is None else [owner])]
    named = set(re.findall(r'iifname (?:!= )?"([^"]*)"', text))
    assert named == {"lo", "tailscale0", *given}
    assert len(text.splitlines()) == len(upkeep.table("agents0", None if owner is None else "eth0").splitlines())


def test_the_firewall_s_unit_checks_its_file_first_and_deletes_only_its_own_table() -> None:
    """Shaped as nftables.service is, before the network, but never its flush: start and reload check the file, then
    load it; stop deletes the product's table alone, so Tailscale's chains stay (X35's E2)."""
    unit = upkeep.units(PROGRAM)[names.FIREWALL_UNIT].splitlines()
    check, load = f"/usr/sbin/nft -c -f {names.FIREWALL}", f"/usr/sbin/nft -f {names.FIREWALL}"
    assert [line for line in unit if line.startswith("Exec")] == [
        f"ExecStartPre={check}",
        f"ExecStart={load}",
        f"ExecReload={check}",
        f"ExecReload={load}",
        f"ExecStop=/usr/sbin/nft delete table inet {names.TABLE}",
    ]
    assert {"DefaultDependencies=no", "Before=network-pre.target shutdown.target", "WantedBy=sysinit.target"} <= set(
        unit
    )
    assert "nftables.service" not in "\n".join(unit)


def test_the_weekly_patch_runs_the_updater_s_patch_with_no_link_written_outside_its_folder() -> None:
    every = upkeep.units(PROGRAM)
    assert set(every) == {names.FIREWALL_UNIT, names.PATCH_TIMER, names.PATCH_UNIT}
    timer, service = every[names.PATCH_TIMER].splitlines(), every[names.PATCH_UNIT].splitlines()
    assert {"OnCalendar=weekly", "RandomizedDelaySec=6h", "Persistent=true", "WantedBy=timers.target"} <= set(timer)
    assert f"ExecStart=/usr/bin/python3 -I -S {PROGRAM} {updater.PATCH}" in service
    assert f"Environment=UV_PYTHON_INSTALL_BIN={updater.ENV['UV_PYTHON_INSTALL_BIN']}" in service
    assert updater.ENV["UV_PYTHON_INSTALL_BIN"] == "0"


@pytest.mark.skipif(
    sys.platform != "linux" or not (shutil.which("systemd-analyze") and Path(upkeep.NFT).exists()),
    reason="systemd reads the units where they run, beside nft",
)
def test_systemd_reads_each_unit(tmp_path: Path) -> None:
    for name, text in upkeep.units(sys.executable).items():
        (tmp_path / name).write_text(text)
    paths = [str(tmp_path / name) for name in upkeep.units(sys.executable)]
    done = subprocess.run(
        ["systemd-analyze", "verify", "--man=no", *paths], capture_output=True, text=True, timeout=60, check=False
    )
    ours = [line for line in done.stderr.splitlines() if str(tmp_path) in line]
    assert (done.returncode, ours) == (0, [])


def test_needrestart_s_one_line_leaves_every_unit_of_the_product_alone() -> None:
    """needrestart reads its conf.d as Perl: one override whose pattern matches every unit of names.UNITS, a job's
    instance among them, and no unit of another's."""
    line = upkeep.needrestart()
    found = re.fullmatch(r"\$nrconf\{override_rc\}\{qr\((?P<pattern>[^)]*)\)\} = 0;\n", line)
    assert found is not None
    pattern = re.compile(found["pattern"])
    instances = [unit.replace("@", "@a1b2") for unit in names.UNITS]
    assert [unit for unit in (*names.UNITS, *instances) if not pattern.match(unit)] == []
    assert [unit for unit in ("ssh.service", "tailscaled.service", "law-x.service") if pattern.match(unit)] == []


def test_unattended_upgrades_patches_the_system_and_never_reboots_it() -> None:
    lines = upkeep.UNATTENDED.splitlines()
    assert lines == [
        'APT::Periodic::Update-Package-Lists "1";',
        'APT::Periodic::Unattended-Upgrade "1";',
        'Unattended-Upgrade::Automatic-Reboot "false";',
    ]
    assert re.fullmatch(r"[A-Za-z0-9_-]+", names.UNATTENDED.rpartition("/")[2])
