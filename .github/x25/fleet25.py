"""X25's macOS half: the administrator's and the trial's own reads and writes of the fake, run with the person's
environment (AGENT_WAREHOUSE_HOME) from the tree: fleet25.py <kit> <tree> <fake's state> <verb> [<word>...].
`built` plants the template's record (its build over root SSH is the live half's), `machine <vmid> <address> <uuid>`
a clone at vmid placed at a machine, `nextid` the next free VMID, `dump` each pool member, `pools` the pools'
comments, `comment <text> [<pool>]` a pool's comment as a hand writes it, `calls [<from>]` the engine's calls."""

import json
import sys
from pathlib import Path

KIT, TREE, S = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
verb, *rest = sys.argv[4:]
sys.path[:0] = [str(KIT / "tests/unit"), str(KIT / "lib")]
from harness import ENGINE_POOL, _pve

from claude_vm import proxmox
from claude_vm.engine import template
from claude_vm.engine.record import Record
from claude_vm.fleet import overrides, paths
from claude_vm.pve import record as block

base = "https://203.0.113.2:8006"
if verb == "built":
    settings = {name: found.value for name, found in overrides.resolve(paths.home(TREE), "pve").items()}
    wanted = template.wanted(settings)
    config = _pve(base, "GET", "nodes/pve/qemu/9000/config")["data"]
    made = Record(
        kind="template",
        uuid=proxmox.smbios_uuid(config),
        build=template.BUILD,
        image="3f9a0c1e7b2d4a58" * 4,
        image_url=str(wanted["image"]),
        packages=tuple(str(wanted["packages"]).split(",")),
    )
    _pve(
        base,
        "PUT",
        "nodes/pve/qemu/9000/config",
        description=block.render(config.get("description", ""), made.fields()),
    )
    _pve(base, "PUT", "pools", poolid=ENGINE_POOL, vms="9000")
elif verb == "machine":
    vmid, address, uuid = int(rest[0]), rest[1], rest[2]
    mac = f"BC:24:11:{vmid // 65536 % 256:02X}:{vmid // 256 % 256:02X}:{vmid % 256:02X}"
    cards = [
        {"name": n, "hardware-address": m, "ip-addresses": [{"ip-address": a, "ip-address-type": "ipv4", "prefix": p}]}
        for n, m, a, p in (("lo", "00:00:00:00:00:00", "127.0.0.1", 8), ("eth0", mac.lower(), address, 24))
    ]
    if uuid != "-":
        _pve(base, "PUT", "fake/clone-uuid", uuid=uuid)
    _pve(base, "PUT", "fake/agent-answer", vmid=vmid, result=json.dumps(cards))
elif verb == "nextid":
    print(_pve(base, "GET", "cluster/nextid")["data"])
elif verb == "dump":
    for guest in _pve(base, "GET", "cluster/resources", type="vm")["data"]:
        if guest.get("pool") != ENGINE_POOL:
            continue
        config = _pve(base, "GET", f"nodes/{guest['node']}/qemu/{guest['vmid']}/config")["data"]
        print(guest["vmid"], guest["status"], config.get("name"), block.parse(config.get("description", "")))
elif verb == "pools":
    print(json.dumps(_pve(base, "GET", "pools")["data"]))
elif verb == "comment":
    _pve(base, "PUT", "pools", poolid=rest[1] if len(rest) > 1 else ENGINE_POOL, comment=rest[0])
elif verb == "calls":
    for line in (S / "pve/calls.log").read_text().splitlines()[int(rest[0]) if rest else 0 :]:
        e = json.loads(line)
        if "aw" in e["agent"] or "agent-warehouse" in e["agent"]:
            print(e["method"], e["path"].replace("/api2/json/", ""), sorted(e["params"]))
