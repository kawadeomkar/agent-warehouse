"""`aw status`: what each VM this project created is doing, and what needs doing next, as one model.

The engine (claude_vm.status.engine) reads, and these turn what it read into one model: what `aw status --json`
prints. claude_vm.tui.status draws the report from it twice: once finished, when the run ends, and over and over while
it runs, with a spinner wherever a value is still being read (docs/architecture/lifecycle.md §4.6).

Nothing here reads or writes anything. Every value a VM supplies is cleaned by status_clean before anything keeps
it, and again by status_report: one line of plain text each (lib/claude_vm/text.py's one_line), so a name, a
directory or a line a tool printed can never start a line of the report of its own.
"""

from __future__ import annotations

import functools
import re
import shlex
import time
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from .. import route as routes
from ..checks import proxmox_name
from ..proxmox import (
    BLOCK_RE,
    ORIGIN_RE,
    built_template,
    proxmox_notes_repos,
    proxmox_tags,
    scsi0_storage,
    ssh_config_blocks,
    ssh_host_key_alias,
)
from ..proxmox import proxmox_read_grant as grant
from ..refs import NAME
from ..text import and_list, one_line, plural
from .lines import sshd_unasked, unlisted_keys

# What status reads and makes has JSON's shape, not a record's: Proxmox's answers and a VM's (whose root chooses every
# byte), the settings, what each host found (a host's child sends it back as JSON) and the report --json prints. A value
# of it is Json, an object of it read is a Part and one made here a Record, each narrowed where it is read, as the
# functions below do (docs/architecture/lifecycle.md §4.6).
type Json = Any
type Part = Mapping[str, Any]
type Record = dict[str, Any]

# The report's sections, in the order they are drawn: vms, storage and capacity read only the API, the rest the VMs
# over SSH too - access for the tailnet column, sign-ins for the roles' reads, system for the probe's system read, work
# for the checkouts.
SECTIONS = ("vms", "storage", "capacity", "access", "sign-ins", "system", "work")
SSH_SECTIONS = frozenset({"access", "sign-ins", "system", "work"})
# A field a VM supplies is cut to this; a role's whole line, which carries a command, to the longer - and a node's
# grant lines, which carry aw init's with the host's --host, and aw's printed lines (key "lines", which other
# settings have not got), each the printer's whole line with its --host, which would lose their end to a field's limit.
FIELD_LIMIT = 120
LINE_LIMIT = 400
LINE_KEYS = frozenset({"line", "grant", "lines", "ways"})
# The keys that carry a command beside those ending _command: an attention item's, and the way on of a VM not read
# for the hop's sake or with no host key filed (the engine's unread_through), which the report makes an item's.
COMMAND_KEYS = frozenset({"command", "hop_hint"})
GIB = 1024**3
LEVELS = ("unread", "problem", "todo")
# The configuration keys the report reads from a VM's config: nothing else, cipassword among what is left out. The
# tags say whether the VM is sized, whose size proxmox_vm_drift then calls no drift; smbios1 holds the identity its
# host key is filed under.
CONFIG_KEYS = (
    "cores",
    "sockets",
    "memory",
    "balloon",
    "onboot",
    "ciuser",
    "sshkeys",
    "ipconfig0",
    "nameserver",
    "searchdomain",
    "scsi0",
    "meta",
    "lock",
    "tags",
    "smbios1",
)


# ------------------------------------------------------------------------------------------------- cleaning ----


# The VM's name in a line the settings give printed whole (aw status's, cli/status_inputs.py's): each VM's put in its
# place, as status/inputs.py's PLACEHOLDER is.
LINE_NAME = "status_placeholder.vm"

TOKEN_REFUSED = "Proxmox refused the token"


def printed_line(settings: Part, key: str, default: str, name: object = "") -> str:
    """The line key names: the one the settings give under "lines", printed whole with its host's flag by aw's printer
    (cli/status_inputs.py's LINES), or the sentence they give under "ways" (its ways), the VM called name put in for
    LINE_NAME; else default, the line as aw says it where the settings give none. A name a shell would read otherwise is
    quoted."""
    printed = (settings.get("lines") or {}).get(key) or (settings.get("ways") or {}).get(key)
    if printed is None:
        return default
    return printed.replace(LINE_NAME, shlex.quote(str(name))) if name else printed


def aliases_line(on: str, name: str = "") -> str:
    """The aliases' line where the settings give none: deploy --only ssh-config as aw's printer writes it, then on,
    the host's flag; of the machine called name alone where name is given, which opens no host."""
    from ..schema import printer

    values = {"names": [name], "only": "ssh-config"} if name else {"only": "ssh-config"}
    return printer.line("deploy", values, refused=False, host_flag="") + on


def _proxmox_way(settings: Part) -> str:
    """What to do where Proxmox was not read: the settings' own way, by the key the engine gave, else its hint."""
    return printed_line(settings, str(settings.get("proxmox_way") or ""), str(settings.get("proxmox_hint") or ""))


def _host_flag(settings: Part) -> str:
    """What ends every aw line status says of a VM, with more than one host: " --host <name>", as a run's own lines
    end - its space put back, since status_clean made the setting one line, trimmed - else ""."""
    flag = str(settings.get("host_flag") or "").strip()
    return f" {flag}" if flag else ""


def _commands_key(key: object) -> bool:
    return key in COMMAND_KEYS or str(key).endswith("_command")


def status_clean(value: Json, limit: int = FIELD_LIMIT, commands: int = FIELD_LIMIT) -> Json:
    """``value`` with every string in it made one line of plain text: a role's line (key "line"), a node's grant
    lines (key "grant") and aw's printed lines (key "lines") cut to LINE_LIMIT, a command (keys ending _command and
    COMMAND_KEYS) to ``commands``, every other string to ``limit``. aw's road gives LINE_LIMIT for ``commands``: its
    commands are the printer's whole lines, whose --host comes last, after a checkout's path of any length. Keys are
    cleaned too. Numbers, booleans and None are kept."""
    if isinstance(value, dict):
        return {
            one_line(k, limit): status_clean(
                v, LINE_LIMIT if k in LINE_KEYS else commands if _commands_key(k) else limit, commands
            )
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [status_clean(v, limit, commands) for v in value]
    if isinstance(value, str):
        return one_line(value, limit)
    return value


def status_sections(only: str | Sequence[str] | None) -> list[str]:
    """The sections asked for, in report order: all of them for none. Refuses one the report has not got."""
    if only is None or only in ("", []):
        return list(SECTIONS)
    asked = [s.strip() for s in (only.split(",") if isinstance(only, str) else only) if str(s).strip()]
    unknown = [s for s in asked if s not in SECTIONS]
    if unknown:
        raise ValueError(f"the report has no section {', '.join(unknown)}: its sections are {' '.join(SECTIONS)}")
    return [s for s in SECTIONS if s in asked]


def status_needs_ssh(sections: Iterable[str]) -> bool:
    """Whether any of these sections reads the VMs over SSH."""
    return any(s in SSH_SECTIONS for s in sections)


def status_listed_read(sections: Iterable[str]) -> bool:
    """Whether these sections read a machine machines.yml lists over SSH: any that reads a VM so, and vms, whose row of
    a machine is what its probe read (§16.3)."""
    asked = set(sections)
    return "vms" in asked or status_needs_ssh(asked)


# ------------------------------------------------------------------------------------------------ the fleet ----


def _data(result: Json) -> Json:
    """The "data" of a registered uri result, or None when the request failed or was skipped."""
    if not isinstance(result, dict) or result.get("status") != 200:
        return None
    body = result.get("json")
    return body.get("data") if isinstance(body, dict) else None


def _config_value(config: Json, key: str) -> Json:
    return config.get(key) if isinstance(config, dict) else None


def _ctime(config: Json) -> int | None:
    match = re.search(r"(?:^|,)ctime=(\d+)", str(_config_value(config, "meta") or ""))
    return int(match.group(1)) if match else None


def _made(entry: Part, config: Json, disk_ctimes: Mapping[object, int]) -> int | None:
    """When a VM or the template was made: its disk's ctime, else its config's."""
    return disk_ctimes.get(entry.get("vmid")) or _ctime(config)


def _pick(config: Json) -> Record:
    return {key: config[key] for key in CONFIG_KEYS if isinstance(config, dict) and key in config}


def _found(entry: Part, config: Json) -> Record:
    """What reading a VM adds to its listing: its address, the config the report keeps, and its own list of
    repositories, taken from its notes here, since the notes are a person's and stay out of that config."""
    return {
        "address": entry.get("address", ""),
        "config": _pick(config),
        "own_repos": proxmox_notes_repos(config.get("description")),
    }


def status_fleet(
    listing: Json,
    tagged: Json = None,
    requested: Json = None,
    addressed: Json = None,
    configs: Json = None,
    lists: Json = None,
    contents: Json = None,
    template_config: Json = None,
    template_drift: Iterable[object] | None = None,
    aliases: Sequence[str] | None = None,
    settings: Part | None = None,
    unread: str = "",
    hosts: Sequence[str] | None = None,
    pending: bool = False,
    hostless: bool = False,
) -> Record:
    """The fleet's findings, as one value: Proxmox, the VMs this project created (with what the listing, their config
    and their agent's address say), the other VMs as totals, the storages, the template and the SSH aliases.

    ``listing`` is /cluster/resources?type=vm; ``tagged`` and ``requested`` which VMs are this project's and which were
    asked for; ``addressed`` the requested VMs with an address, ``configs`` its config results, each with the VM it read
    as ``claude_vm_item``; ``lists`` the results of reading /version and the storages' listing; ``contents`` the results
    of reading each storage's disks, each with its ``item``; ``template_config`` the result of reading the template's
    config (base_template's), and ``template_drift`` how it differs from what its settings would build
    (pve/template.py's judge), which the next aw deploy rebuilds; ``aliases`` the names the managed SSH config holds, or
    None with the aliases off; ``settings`` what the inventory says; ``unread`` why Proxmox could not be read, if it
    could not; ``hosts`` the inventory's own hosts (claude_vm_inventory_hosts), whose names a VM is never read under;
    with ``pending``, the fleet as the listing alone has it, drawn while the rest of Proxmox is read; with
    ``hostless``, a read of the listed machines alone, which reads no Proxmox host and so has no template.
    """
    settings = dict(settings or {})
    if unread or not isinstance(listing, list):
        return {"settings": settings, "proxmox": {"unread": unread or "Proxmox did not list the VMs"}, "vms": []}
    read = {r["item"]: _data(r) for r in lists or [] if isinstance(r, dict) and isinstance(r.get("item"), str)}
    version = read.get("version") if isinstance(read.get("version"), dict) else {}
    storages = read.get("cluster/resources?type=storage") or []
    nodes = read.get("cluster/resources?type=node") or []
    # The pools whose members the token may read: Proxmox names a guest's pool in the listing only for those.
    pools_read = {
        str(p.get("pool"))
        for p in read.get("cluster/resources?type=pool") or []
        if isinstance(p, dict) and p.get("pool")
    }
    contents = {
        f"{r['item'].get('node')}/{r['item'].get('storage')}": _data(r) or []
        for r in contents or []
        if isinstance(r, dict) and isinstance(r.get("item"), dict)
    }
    template_config = _data(template_config) or {}
    # When each VM was made: its disk's ctime in the storage's content. A clone's config carries the template's
    # meta ctime (Proxmox VE 9.2, checked on a real clone), so that says nothing of the clone.
    disk_ctimes: dict[object, int] = {}
    for volumes in contents.values():
        for volume in volumes if isinstance(volumes, list) else []:
            if not isinstance(volume, dict) or not re.search(r":(base|vm)-\d+-disk-\d+\Z", str(volume.get("volid"))):
                continue
            try:
                # A volume whose ID or time is no number is skipped, by the int() that raises on it.
                # pyrefly: ignore[bad-argument-type]
                vmid, ctime = int(volume.get("vmid")), int(volume.get("ctime"))
            except (TypeError, ValueError):
                continue
            disk_ctimes[vmid] = min(ctime, disk_ctimes.get(vmid, ctime))
    given = [n for n in settings.get("names") or [] if n]
    entries = [e for e in listing if isinstance(e, dict) and e.get("type", "qemu") == "qemu"]
    tagged_ids = {e.get("vmid") for e in tagged or [] if isinstance(e, dict)}
    ours = [e for e in tagged or [] if isinstance(e, dict) and not e.get("template")]
    requested = [e for e in requested or [] if isinstance(e, dict) and not e.get("template")]
    others = [e for e in entries if e.get("vmid") not in tagged_ids and not e.get("template")]
    named = {e.get("name") for e in ours}
    unmatched = [n for n in given if n not in named]
    nameless = [{"vmid": e.get("vmid"), "node": e.get("node")} for e in ours if "name" not in e] if unmatched else []
    tag = str(settings.get("tag", "agent-warehouse")).lower()
    # Each config by the VM its result names, never by position: a read that was skipped would shift the rest.
    read_configs: dict[object, Part] = {}
    for result in (configs or {}).get("results", []) if isinstance(configs, dict) else configs or []:
        if isinstance(result, dict):
            item = result.get("claude_vm_item") or result.get("item") or {}
            if isinstance(item, dict):
                read_configs[item.get("vmid")] = _data(result) or {}
    by_vmid = {
        e.get("vmid"): _found(e, read_configs.get(e.get("vmid")) or {}) for e in addressed or [] if isinstance(e, dict)
    }
    counts = {}
    for entry in requested:
        if "name" in entry:
            counts[entry["name"]] = counts.get(entry["name"], 0) + 1
    template_name = settings.get("template_name")
    # The one whose config was read; a container at the base template's ID too, which deploy refuses.
    built = base_template([e for e in listing if isinstance(e, dict)], settings)
    template = (
        {
            "name": template_name,
            "vmid": built.get("vmid"),
            "node": built.get("node"),
            "storage": scsi0_storage(_config_value(template_config, "scsi0")),
            # Its config's ctime, which a clone of it carries; and when it was made, by its disk as a VM is, since a
            # template made from a clone - a golden, or one of your own - carries its source's ctime too.
            "ctime": _ctime(template_config or {}),
            "built": _made(built, template_config or {}, disk_ctimes),
            "drift": [str(d) for d in template_drift or []],
            "rebuild": bool(settings.get("template_rebuild", True)),
        }
        if built
        else None
    )
    vms = []
    for entry in sorted(requested, key=lambda e: ("name" not in e, str(e.get("name", "")), e.get("vmid", 0))):
        found = by_vmid.get(entry.get("vmid"), {})
        name = entry.get("name")
        status = entry.get("status", "unknown")
        reason = ""
        if status == "unknown":
            reason = "node"
        elif name is None:
            reason = "nameless"
        elif counts.get(name, 0) > 1:
            reason = "duplicate"
        elif not NAME.fullmatch(name) or name in (hosts or ["localhost"]):
            reason = "name"
        config = found.get("config", {})
        vms.append(
            {
                "name": name,
                "vmid": entry.get("vmid"),
                "node": entry.get("node"),
                "status": status,
                "cpu": entry.get("cpu"),
                "vcpus": entry.get("maxcpu"),
                "mem": entry.get("mem"),
                "maxmem": entry.get("maxmem"),
                "uptime": entry.get("uptime"),
                "maxdisk": entry.get("maxdisk"),
                "address": found.get("address", ""),
                # The name its host key is filed under, from its config's SMBIOS UUID: never the address it reports.
                "key_alias": ssh_host_key_alias(config),
                # The reader's to say, from the VM's record (cli/status_pool.py's Pool.fleet).
                "unfinished": False,
                "config": config,
                "own_repos": found["own_repos"]["names"] if found.get("own_repos", {}).get("own") else None,
                "created": _made(entry, config, disk_ctimes),
                # Read by name: a VM that is not can only be shown from the listing.
                "read": reason == "",
                "skipped": reason,
            }
        )
    disk_storages = {scsi0_storage(_config_value(vm["config"], "scsi0")) for vm in vms} - {""}
    wanted = disk_storages | {settings.get("storage", "")} - {""}
    ours_vmids = {vm["vmid"] for vm in vms} | {e.get("vmid") for e in ours}
    shown = []
    for entry in storages or []:
        if not isinstance(entry, dict) or entry.get("storage") not in wanted:
            continue
        volumes = contents.get(f"{entry.get('node')}/{entry.get('storage')}") or []
        sizes = [v for v in volumes if isinstance(v, dict) and isinstance(v.get("size"), (int, float))]
        shown.append(
            {
                "storage": entry.get("storage"),
                "node": entry.get("node"),
                "type": entry.get("plugintype", ""),
                "used": entry.get("disk"),
                "total": entry.get("maxdisk"),
                "ours": sum(v["size"] for v in sizes if v.get("vmid") in ours_vmids),
                "provisioned": sum(v["size"] for v in sizes) if sizes else None,
                "shared": bool(entry.get("shared")),
            }
        )
    shown.sort(key=lambda s: (s["storage"] != settings.get("storage"), s["storage"], s["node"]))
    return {
        "settings": settings,
        "proxmox": {
            "unread": "",
            "version": version.get("version", ""),
            "nodes": sorted({e.get("node") for e in entries if e.get("node")}),
        },
        "vms": vms,
        "unmatched": unmatched,
        "nameless": nameless,
        "others": {
            "count": len(others),
            "vcpus": sum(int(e.get("maxcpu") or 0) for e in others),
            "mem": sum(int(e.get("maxmem") or 0) for e in others),
            "running": sum(1 for e in others if e.get("status") == "running"),
            "nodes": sorted({e.get("node") for e in others if e.get("node")}),
        },
        "storages": shown,
        "capacity": status_capacity(
            nodes,
            [e for e in listing if isinstance(e, dict) and e.get("type", "qemu") in ("qemu", "lxc")],
            settings.get("api_user") or "",
            settings.get("api_token") or "",
            _host_flag(settings),
            printed_line(settings, "init", ""),
        ),
        "template": template
        if template or hostless
        else {"name": template_name, "missing": True, "custom": bool(settings.get("template_custom"))},
        "goldens": {
            "count": len(
                [e for e in entries if e.get("template") and str(e.get("name", "")).startswith(f"{tag}-golden-")]
            ),
            "building": sorted(
                str(e.get("name"))
                for e in entries
                if not e.get("template")
                and str(e.get("name", "")).startswith(f"{tag}-build-")
                and f"{tag}-build" in proxmox_tags(e.get("tags"))
            ),
        },
        "aliases": aliases,
        "pending": bool(pending),
        # The guests of the fleet that are no member of the project's pool: the reader's to say (Pool.fleet), none
        # here; whether the token may read its members.
        "pool_outside": [],
        "pool_read": _pool(settings) in pools_read,
    }


def status_capacity(
    nodes: Json, entries: Sequence[Part], user: str, token: str, host_flag: str = "", init: str = ""
) -> list[Record]:
    """Each node's CPU threads and memory beside what the guests on it hold - every VM and container, this project's and
    others' - for the size of the next one: how much memory is in use now and free, and how much the running VMs could
    take of it (``unallocated``, which ballooning and an idle guest can leave above what is free). A node's figures are
    read only with Sys.Audit; without it Proxmox lists the node alone, ``read`` is false, and ``grant`` says how to
    give it to the API token ``token`` of ``user`` (the host file's token_id and token_user): the lines the report
    prints, and an agent reads in the JSON - aw init's run, ending with ``host_flag``, on a host of one node, and the
    commands in a cluster, where that run grants it on one node only. init is that run's line where the caller printed
    it (aw status's), else the default."""
    # Each node a JSON object of Proxmox's, its figures read as numbers only where read holds each to be one.
    named: list[Json] = sorted(
        (n for n in nodes or [] if isinstance(n, dict) and n.get("node")), key=lambda n: n["node"]
    )
    shown: list[Record] = []
    for node in named:
        on = [e for e in entries if e.get("node") == node["node"] and not e.get("template")]
        held = {
            state: {
                "vms": sum(1 for e in vms if e.get("type", "qemu") == "qemu"),
                "containers": sum(1 for e in vms if e.get("type") == "lxc"),
                "vcpus": sum(int(e.get("maxcpu") or 0) for e in vms),
                "memory": sum(int(e.get("maxmem") or 0) for e in vms),
            }
            for state, vms in (
                ("running", [e for e in on if e.get("status") == "running"]),
                ("stopped", [e for e in on if e.get("status") != "running"]),
            )
        }
        threads, memory, used = node.get("maxcpu"), node.get("maxmem"), node.get("mem")
        read = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (threads, memory, used))
        shown.append(
            {
                "node": node["node"],
                "status": node.get("status", ""),
                "read": read,
                "threads": int(threads) if read else None,
                "cpu": node.get("cpu") if read else None,
                "memory": int(memory) if read else None,
                "memory_used": int(used) if read else None,
                "memory_free": int(memory) - int(used) if read else None,
                "unallocated": int(memory) - held["running"]["memory"] if read else None,
                **held,
                "grant": []
                if read or node.get("status", "") not in ("online", "")
                else grant(node["node"], user, token, host_flag, cluster=len(named) > 1, init=init),
            }
        )
    return shown


def status_storages(lists: Json, storage: str) -> list[Record]:
    """The storages to read the disks of: those named ``storage`` in the storages' listing, one per node."""
    for result in lists or []:
        if isinstance(result, dict) and result.get("item") == "cluster/resources?type=storage":
            return [
                {"node": e.get("node"), "storage": e.get("storage")}
                for e in _data(result) or []
                if isinstance(e, dict) and e.get("storage") == storage and e.get("status", "available") == "available"
            ]
    return []


def status_aliases(text: str, enabled: bool = True) -> list[str] | None:
    """The VM names the managed SSH config has an alias for, or None with the aliases off: its blocks as the prune and
    the writes read them (``ssh_config_blocks``), by their markers."""
    if not enabled:
        return None
    return [block["name"] for block in ssh_config_blocks(text or "")]


# §16.4
LISTED_ORIGIN = "machines"
FLEET_LINE = re.compile(r"^# fleet: (?P<fleet>\S+)$", re.M)


def status_listed_aliases(text: str, fleet_id: str) -> list[str]:
    """The names of the machines machines.yml lists whose alias the managed SSH config holds for the fleet fleet_id:
    each block that records the listed machines' origin and that fleet's ID, as engine/aliases.py's ours reads one."""
    found = []
    for match in BLOCK_RE.finditer(text or ""):
        origin, fleet = ORIGIN_RE.search(match.group("body")), FLEET_LINE.search(match.group("body"))
        if origin and origin.group("origin") == LISTED_ORIGIN and fleet and fleet.group("fleet") == fleet_id:
            found.append(match.group("name"))
    return found


# ------------------------------------------------------------------------------------------- one VM's API ----


def _buckets(
    points: Json, now: float, hours: int = 24, count: int = 12, key: str = "cpu", since: Json = None
) -> list[float | None]:
    """``points`` (rrddata) as ``count`` averages of ``key`` over the last ``hours``, by timestamp; None where the
    VM has no point in a bucket. Either resolution reads the same: Proxmox VE 9's minute or 8's twenty minutes.
    Nothing from before ``since``, when the VM was made: Proxmox keeps a VMID's history, and an ID used again
    carries the deleted VM's."""
    span = hours * 3600 / count
    start = now - hours * 3600
    floor = max(start, since) if isinstance(since, (int, float)) else start
    sums, ns = [0.0] * count, [0] * count
    for point in points or []:
        if not isinstance(point, dict) or not isinstance(point.get(key), (int, float)):
            continue
        t = point.get("time")
        if not isinstance(t, (int, float)) or t < floor or t > now:
            continue
        i = min(int((t - start) // span), count - 1)
        sums[i] += float(point[key])
        ns[i] += 1
    return [round(sums[i] / ns[i], 4) if ns[i] else None for i in range(count)]


def _pressure(points: Json, now: float, since: Json = None) -> float | None:
    """The VM's CPU pressure ("some") over the last hour, as a fraction; None where Proxmox keeps none (VE 8)."""
    floor = max(now - 3600, since) if isinstance(since, (int, float)) else now - 3600
    values = [
        float(p["pressurecpusome"])
        for p in points or []
        if isinstance(p, dict)
        and isinstance(p.get("pressurecpusome"), (int, float))
        and isinstance(p.get("time"), (int, float))
        and floor <= p["time"] <= now
    ]
    if not values:
        return None
    # A percentage, as the kernel's pressure files give it (some avg10=0.50 is half a percent).
    return round(sum(values) / len(values) / 100, 4)


def status_vm_api(results: Json, now: float | None = None, since: Json = None) -> Record:
    """One VM's API reads (status/current, rrddata, pending and the agent) as its "api" part.

    ``results`` is each read's result, with ``item.name`` saying which read it was; ``since`` when
    the VM was made, before which its history is another VM's of the same ID."""
    now = time.time() if now is None else now
    by = {}
    for result in results or []:
        if isinstance(result, dict) and isinstance(result.get("item"), dict):
            by[result["item"].get("name")] = _data(result)
    current = by.get("current") if isinstance(by.get("current"), dict) else {}
    rrd = by.get("rrddata") if isinstance(by.get("rrddata"), list) else []
    pending = by.get("pending") if isinstance(by.get("pending"), list) else []
    fsinfo = (by.get("fsinfo") or {}).get("result") if isinstance(by.get("fsinfo"), dict) else None
    osinfo = (by.get("osinfo") or {}).get("result") if isinstance(by.get("osinfo"), dict) else None
    root = None
    for fs in fsinfo or []:
        if isinstance(fs, dict) and fs.get("mountpoint") == "/" and isinstance(fs.get("total-bytes"), (int, float)):
            root = {"used": fs.get("used-bytes"), "total": fs.get("total-bytes"), "type": fs.get("type", "")}
    return {
        "read": bool(current),
        "state": current.get("status"),
        "qmpstatus": current.get("qmpstatus"),
        "uptime": current.get("uptime"),
        "cpu": current.get("cpu"),
        "mem": current.get("mem"),
        "maxmem": current.get("maxmem"),
        "cpu_24h": _buckets(rrd, now, since=since),
        "pressure_1h": _pressure(rrd, now, since),
        "pending": sorted(
            p.get("key") for p in pending if isinstance(p, dict) and ("pending" in p or "delete" in p) and p.get("key")
        ),
        "root": root,
        "os": {"pretty": osinfo.get("pretty-name"), "kernel": osinfo.get("kernel-release")}
        if isinstance(osinfo, dict)
        else None,
    }


SYSTEM_KEYS = (
    "os",
    "kernel",
    "kernel_newest",
    "reboot_required",
    "reboot_packages",
    "load",
    "memory",
    "uptime",
    "upgrades",
    "upgrades_pending",
    "security",
    "claude",
    "vscode_windows",
    "editor_windows",
    "editor_windows_by",
    "unread",
)


def _read(result: Json) -> bool:
    """Whether a module's registered result holds what it read: a result, not failed, unreachable or skipped."""
    return isinstance(result, dict) and not (result.get("failed") or result.get("unreachable") or result.get("skipped"))


def status_system_read(result: Json) -> Record | None:
    """What the probe read of a VM's system, as the "system" part: its fields alone, or None when it was not read."""
    if not _read(result):
        return None
    return {key: result.get(key) for key in SYSTEM_KEYS}


# ------------------------------------------------------------------------------------------------ the model ----


def fmt_gib(value: object) -> str:
    if not isinstance(value, (int, float)) or value <= 0:
        return "—"
    gib = value / GIB
    return f"{gib:.1f}" if gib < 10 else f"{gib:.0f}"


def uptime_said(seconds: object) -> str:
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return ""
    s = int(seconds)
    if s >= 86400:
        return f"{s // 86400} d {s % 86400 // 3600} h"
    if s >= 3600:
        return f"{s // 3600} h {s % 3600 // 60} m"
    if s >= 60:
        return f"{s // 60} m"
    return f"{s} s"


def ago(seconds: object) -> str:
    """How long ago seconds back was, as the report says a time past; "" for no time or one to come."""
    if not isinstance(seconds, (int, float)) or seconds < 0:
        return ""
    s = int(seconds)
    if s >= 86400:
        return f"{s // 86400} d ago"
    if s >= 3600:
        return f"{s // 3600} h ago"
    if s >= 60:
        return f"{s // 60} m ago"
    return "just now"


def _item(level: str, vm: str | None, text: str, command: str = "", source: str = "status") -> Record:
    """An attention item about vm - a VM, a storage, the template or Proxmox - which is also what it is said under."""
    return {"level": level, "vm": vm, "source": source, "subject": vm, "text": text, "command": command}


def _add(items: list[Record], vm: str | None, level: str, text: str, command: str = "", source: str = "status") -> None:
    """An attention item about vm, appended to items."""
    items.append(_item(level, vm, text, command, source))


def _full(used: float, total: float) -> tuple[float, str | None]:
    """How full a disk is, and what that asks for: a problem from 90%, something to do from 80%, else nothing."""
    fill = used / total
    return fill, "problem" if fill >= 0.9 else "todo" if fill >= 0.8 else None


def _drift_item(vm: Part, drift: Part, settings: Part) -> Record | None:
    on = _host_flag(settings)
    hardware = drift.get("hardware") or []
    cloud_init = drift.get("cloud_init") or []
    if not hardware and not cloud_init:
        return None
    asks: list[str] = []
    has: list[str] = []
    wanted = {d.get("setting"): d.get("wanted") for d in hardware}
    # A fixed allocation, the default, asks for its memory twice: said once.
    if "memory" in wanted and wanted.get("balloon") == wanted.get("memory"):
        hardware = [d for d in hardware if d.get("setting") != "balloon"]
    for d in hardware:
        setting, wanted, got = d.get("setting"), d.get("wanted"), d.get("has")
        if setting == "cores":
            asks.append(plural(int(wanted), "core"))
            has.append(plural(int(got), "core"))
        elif setting == "memory":
            asks.append(f"{fmt_gib(int(wanted) * 1024**2)} GiB of memory")
            has.append(f"{fmt_gib(int(got) * 1024**2)} GiB")
        elif setting == "balloon":
            asks.append(f"a minimum of {fmt_gib(int(wanted) * 1024**2)} GiB")
            has.append(f"a minimum of {fmt_gib(int(got) * 1024**2)} GiB")
        elif setting == "disk":
            asks.append(f"a {fmt_gib(wanted)} GiB disk")
            has.append(f"a {fmt_gib(got)} GiB disk")
        elif setting == "onboot":
            asks.append("a start at boot" if wanted else "no start at boot")
            has.append("no start at boot" if wanted else "a start at boot")
    name = vm["name"]
    parts = []
    if asks:
        parts.append(f"the settings ask for {and_list(asks)}; {name} has {and_list(has)}")
    if cloud_init:
        parts.append(f"{'Its' if parts else 'its'} cloud-init {and_list(cloud_init)} differ from the settings")
    text = ". ".join(parts)
    command = f"aw deploy {name} --only provision --set proxmox_vm_force_update=true{on}"
    note = f"(this also resets {name}'s tags, and starts it if it is stopped"
    if "repair" in (settings.get("lines") or {}):
        # The repair one run's --set gives (card G3's), which keeps the VM's tags as they are.
        command = printed_line(settings, "repair", command, name)
        note = "(this also starts it if it is stopped"
    if cloud_init:
        note += "; its next boot then runs as a new cloud-init instance"
        # aw's VMs keep their host keys at a new instance once the system play or their image wrote its drop-in
        # (playbooks/system.yml, card F22). One whose first deploy did not finish may have none, and no read says.
        if "repair" not in (settings.get("lines") or {}):
            note += ", which regenerates its SSH host keys"
        elif vm.get("unfinished"):
            note += ", which may regenerate its SSH host keys"
    return _item("todo", name, text, f"{command} {note})")


def _vm_items(vm: Part, settings: Part, live: bool) -> list[Record]:
    """The attention items of one VM, from what was read of it; of a machine read over SSH alone, which has no Proxmox
    half, its alias's (_unaliased) and its marker's (_marker_items)."""
    items: list[Record] = []
    if vm.get("kind") == "machine":
        return [*_unaliased(vm, settings), *_marker_items(vm)]
    name = vm.get("name") or f"VMID {vm.get('vmid')}"
    # With more than one host, what ends each aw line, so that pasted later it reaches this host's VM.
    on = _host_flag(settings)
    add = functools.partial(_add, items, name)
    skipped = vm.get("skipped")
    if skipped == "node":
        add(
            "unread",
            f"its node {vm.get('node')} is down, so Proxmox lists no more of it",
            "start the node, or remove the VM from Proxmox if the node is gone",
        )
        return items
    if skipped == "duplicate":
        add(
            "problem",
            f"more than one VM tagged {settings.get('tag', 'agent-warehouse')} is named {name}: deploy and"
            " destroy refuse both, and status reads neither past the listing",
            "rename or remove the duplicates in Proxmox",
        )
        return items
    if skipped == "name":
        add("unread", "its name is not one a recipe takes, so status reads no more of it", "rename it in Proxmox")
        return items
    if skipped == "nameless":
        return items
    if vm.get("unfinished"):
        deploy = printed_line(settings, "deploy", f"aw deploy {name}{on}", name)
        add("todo", "its first deploy did not finish", deploy)

    api = vm.get("api")
    if api is None and not live and vm.get("read"):
        add("unread", "Proxmox did not answer for it")
    status = vm.get("state")
    if status == "running" and not vm.get("address") and api is not None:
        if (vm.get("uptime") or 0) > 180:
            add(
                "unread",
                f"it has run {uptime_said(vm.get('uptime'))} and its guest agent reports no address on"
                f" {settings.get('nic', 'net0')}",
                "check the guest agent in Proxmox's console for it",
            )
    drift = vm.get("drift")
    if drift:
        item = _drift_item(vm, drift, settings)
        if item:
            items.append(item)
    if api and api.get("pending"):
        add(
            "todo",
            f"{and_list(api['pending'])} changed in Proxmox and {'waits' if len(api['pending']) == 1 else 'wait'}"
            " for a restart",
            f"restart {name} from Proxmox",
        )
    root = vm.get("root")
    if root and isinstance(root.get("used"), (int, float)) and root.get("total"):
        fill, level = _full(root["used"], root["total"])
        if level:
            add(
                level,
                f"its root disk is {fill:.0%} full ({fmt_gib(root['used'])} of {fmt_gib(root['total'])} GiB):"
                " Claude, Docker and apt fail on a full one",
                printed_line(settings, "disk", "", name),
            )
    return items + _unaliased(vm, settings)


def _unaliased(vm: Part, settings: Part) -> list[Record]:
    """The line of a running VM, or a machine its probe reached, of which the managed SSH config holds no alias, where
    the aliases are on."""
    if not settings.get("aliases_enabled") or vm.get("alias") is not False:
        return []
    if not vm.get("address") or vm.get("state") != "running":
        return []
    if _is_machine(vm):
        # §16.3
        line = aliases_line("", str(vm.get("name")))
    else:
        line = printed_line(settings, "ssh_config", aliases_line(_host_flag(settings)))
    return [_item("todo", vm.get("name"), "it has no SSH alias", line)]


def short_kernel(release: object) -> str:
    """A kernel release as the report shows it: Ubuntu's flavour suffix dropped (6.8.0-85-generic is 6.8.0-85)."""
    return re.sub(r"-(generic|virtual|kvm|lowlatency)$", "", str(release or ""))


def status_work_read(result: Json, directory: str) -> Record | None:
    """What the probe read of a VM's checkouts, as the "work" part: the directory read, how many
    checkouts and extra worktrees it holds, and per checkout what is on no remote or not committed. None when it was
    not read."""
    if not _read(result):
        return None
    checkouts = [c for c in result.get("checkouts") or [] if isinstance(c, dict) and isinstance(c.get("work"), dict)]
    repositories: list[Record] = []
    for checkout in checkouts:
        work = checkout["work"]
        trees = [t for t in work.get("worktrees") or [] if isinstance(t, dict)]
        unpushed = [u for u in work.get("unpushed") or [] if isinstance(u, dict)]
        repositories.append(
            {
                "name": checkout.get("name"),
                "worktrees": len(trees),
                "commits_on_no_remote": sum(int(u.get("commits") or 0) for u in unpushed),
                "branches_on_no_remote": len(unpushed),
                "detached_commits": sum(int(t.get("own_commits") or 0) for t in trees),
                "dirty_worktrees": sum(1 for t in trees if t.get("dirty")),
                "stashes": int(work.get("stashes") or 0),
            }
        )
    return {
        "dir": directory,
        "checkouts": len(checkouts),
        "worktrees": sum(max(0, r["worktrees"] - 1) for r in repositories),
        "repositories": repositories,
    }


def work_said(repository: Part) -> str:
    """What of one checkout is on no remote or not committed, in words; "" for nothing."""
    parts = []
    if repository.get("commits_on_no_remote"):
        parts.append(
            f"{plural(repository['commits_on_no_remote'], 'commit')} on"
            f" {plural(repository['branches_on_no_remote'], 'branch', 'branches')}"
        )
    if repository.get("detached_commits"):
        parts.append(f"{plural(repository['detached_commits'], 'commit')} on a detached HEAD")
    if repository.get("stashes"):
        parts.append(plural(repository["stashes"], "stash", "stashes"))
    if repository.get("dirty_worktrees"):
        dirty = repository["dirty_worktrees"]
        parts.append(
            "changes not committed"
            if dirty == 1 and repository.get("worktrees", 1) == 1
            else f"changes in {plural(dirty, 'worktree')}"
        )
    return f"{repository.get('name')}: {', '.join(parts)}" if parts else ""


# What ssh says of an address this machine has no way to: no route there, or the network down here.
NO_ROUTE_RE = re.compile(r"no route to host|network is unreachable|host is down", re.I)


UNPINNED = "aw-gate: refused: not the pinned script"
# §16.11
# At a controller (settings' key_holder), the read job's key refused: a VM is read as guest/reader.py's ACCOUNT, a
# listed machine as its own account by its line (card L93).
READ_DENIED = "not read: it refused the controller's read job's key as {account}"
READ_DENIED_WAY = {
    "vm": "{configure} makes the read job's account {account} on {name} with its key, as each configure there does",
    "machine": (
        "{configure} puts the read job's line on {account} at {name} again, as each configure there does, unless a copy"
        " of it commented out stands in that account's keys, the owner's no, which it leaves: look there first"
    ),
}
# Where the gate's words refuse the VM user or the workspace, no configure makes the account (review 730's L2).
READ_UNTAKEN = (
    "not read: the controller's status does not read {user} on {name} ({why}), so no configure makes its read job's"
    " account there"
)
FILED_CHANGED = (
    "not read: the SSH host key at {address} is not the one the controller's key holder files for {name} ({alias}):"
    " {name} was made again or renamed, another machine answers at that address, or another VM has its identity; find"
    " out which first, since no command the controller runs files another key"
)


def status_refusal(said: object) -> str:
    """What kind of refusal ssh's message is, read from the whole of it before anything is cut: "unpinned" (a reader's
    gate that pins another release's probe), "changed" (a host key other than the one this machine holds), "unknown"
    (none held), "timeout", "refused", "denied", or ""."""
    low = str(said or "").lower()
    if UNPINNED in low:
        return "unpinned"
    if "host identification has changed" in low or ("host key for" in low and "has changed" in low):
        return "changed"
    if "host key verification failed" in low or "host key is known" in low:
        return "unknown"
    if "timed out" in low or "timeout" in low:
        return "timeout"
    if "connection refused" in low:
        return "refused"
    if "permission denied" in low:
        return "denied"
    return ""


# What a machine machines.yml lists (aw status's kind "machine") is said with, where a VM's line would be false: it is
# reached at its own account and port and is no Proxmox guest (card J4). Each is said by _for_machine. The rest of a
# machine's own wording is _login's account and port, put into the lines a VM shares, and the branches of _ssh_refusal
# and _ssh_items on _is_machine that drop a VM's way on (Proxmox's console, a new VM's host key, the direct route). Its
# keys lines name its configure as a VM's do, since a listed machine's configure is a VM's (cards J7, J19).
MACHINE_LINES: dict[str, str] = {
    "check": "check that {name} is on, and that its sshd runs",
    "denied": "check the authorized_keys of {user} on {name} against the key this machine offers",
    "changed": "not read: the SSH host key at {address} is not the one this machine holds for {name}. {name}'s system"
    " was installed again or its host keys made anew, or another machine answers at that address",
    "unkeyed": "the line beside this files it: unasked from the fleet's vault where that keeps it, else at a terminal"
    " alone, which shows its key's fingerprint and files it on your y, and asks before it adopts {name} where no"
    " marker names this fleet",
    "changed_way": "find out which first. If {name}'s host keys are new: {way}",
    "restart": "restart it",
    "restart_busy": "restart it once they are done",
    "unfinished": "no deploy of it in this fleet has yet run every part, so a deploy with --tags refuses it",
}


# What a listed machine's marker says that refuses a run (status/found.py's held; §16.4), each said by _marker_items
# with the deploy that takes it: by its state, or by its reason where something stands in its way or a newer release's.
MARKER_LINES: dict[str, tuple[str, str, str]] = {
    "absent": (
        "todo",
        "it carries no marker, so it is not adopted into this fleet: a run that names it with nobody there to answer"
        " refuses it, and one that names none leaves it out",
        "{deploy} at a terminal asks before it adopts it, and {adopt} adopts it with nobody there",
    ),
    "other-fleet": (
        "problem",
        "its marker names fleet {fleet}, another fleet's, so this fleet's runs refuse it: a machine is in one fleet"
        " at a time",
        "{deploy} at a terminal takes it from that fleet once you type {name}, and {adopt} with nobody there",
    ),
    "controller": (
        "problem",
        "its marker names a controller, {controller}, which holds it, so this fleet's runs refuse it",
        "{deploy} at a terminal takes it from that controller once you type {name}",
    ),
    "unreadable": (
        "problem",
        "its marker cannot be read ({reason}), so this fleet's runs refuse it",
        "{deploy} at a terminal replaces it once you type {name}",
    ),
    "content": (
        "problem",
        "its marker cannot be read ({reason}): a newer release may have written it, so this fleet's runs refuse it",
        "{deploy} at a terminal replaces it once you type {name}",
    ),
    "directory": (
        "problem",
        "a directory stands where its marker goes, {path}, so this fleet's runs refuse it",
        "remove that by hand, then {deploy} at a terminal asks before it adopts it",
    ),
    "not-a-regular-file": (
        "problem",
        "something that is not a folder stands on the way to its marker, {path}, so this fleet's runs refuse it",
        "remove that by hand, then {deploy} at a terminal asks before it adopts it",
    ),
}


def _marker_items(vm: Part) -> list[Record]:
    """What a listed machine's marker, as its probe read it, says that refuses a run (MARKER_LINES), or that it names no
    whole configure yet (status/found.py's unfinished), or why it was not read; none for this fleet's finished marker,
    or none asked."""
    from ..guest import marker
    from ..schema import printer

    name = str(vm.get("name"))
    deploy = printer.line("deploy", {"names": [name]}, refused=False, host_flag="")
    if vm.get("unfinished"):
        return [_item("todo", name, _for_machine("unfinished"), deploy)]
    held = (vm.get("ssh") or {}).get("marker") or {}
    if held.get("unread"):
        return [_item("unread", name, f"its marker was not read: {held['unread']}")]
    reason = held.get("reason")
    key = reason if reason in MARKER_LINES else held.get("state")
    if key not in MARKER_LINES:
        return []
    level, text, way = MARKER_LINES[key]
    adopt = printer.line("deploy", {"names": [name], "adopt": True}, refused=False, host_flag="")
    values = {**held, "name": name, "path": marker.PATH, "deploy": deploy, "adopt": adopt}
    return [_item(level, name, text.format(**values), way.format(**values))]


def _is_machine(vm: Part) -> bool:
    return vm.get("kind") == "machine"


def _for_machine(key: str, **values: object) -> str:
    """The line key names for a machine machines.yml lists (MACHINE_LINES), values put in."""
    return MACHINE_LINES[key].format(**values)


def _login(vm: Part, settings: Part) -> tuple[str, str]:
    """The account ssh logs in to vm as and what a person's ssh line takes for its port: a machine's own (" -p <port>"
    where it is not 22), else vm_user and nothing."""
    if _is_machine(vm):
        port = vm.get("port")
        return str(vm.get("user") or "dev"), f" -p {port}" if port and port != 22 else ""
    return settings.get("vm_user") or "dev", ""


def _ssh_to(vm: Part, settings: Part, via: str, terminal: bool = False) -> str:
    """The words a person's ssh to vm takes before a command, with -t where terminal: a listed machine's alias where the
    managed SSH config holds it, which carries its identity, its key file and its route (card J12a), else the
    account at the address, through via and at the port _login gives."""
    tty = " -t" if terminal else ""
    if _is_machine(vm) and vm.get("alias"):
        return f"ssh{tty} {vm.get('name')}"
    user, port = _login(vm, settings)
    return f"ssh{via}{port}{tty} {user}@{vm.get('address') or vm.get('name')}"


def _ssh_refusal(vm: Part, ssh: Part, settings: Part) -> tuple[str, str]:
    """What ssh's refusal of a VM means, and what to do about it: (text, command)."""
    name = vm.get("name")
    address = vm.get("address") or name
    user = _login(vm, settings)[0]
    machine = _is_machine(vm)
    on = _host_flag(settings)
    said = ssh.get("unreachable") or ""
    configure = printed_line(settings, "configure", f"aw deploy {name} --only configure{on}", name)
    kind = ssh.get("refusal") or status_refusal(said)
    alias = vm.get("key_alias") or ""
    held = f"{alias} in {settings.get('known_hosts') or 'the project known_hosts file'}" if alias else address
    if kind == "unpinned":
        return (
            f"not read: the read job's key on {name} pins another release's probe",
            printed_line(settings, "deploy", f"aw deploy {name}{on}", name) if machine else configure,
        )
    if kind == "floor":
        from ..guest import bundle

        floor = ".".join(map(str, bundle.FLOOR))
        way = f"install a system on {name} whose" if machine else f"make {name} again from a template whose system's"
        return (
            f"not read: {one_line(said, 160)}, which every run of aw's on it needs, so none reads or configures it",
            f"{way} python3 is {floor} or later",
        )
    if kind == "unkeyed":
        return (f"not read: {one_line(said, 240)}; {_for_machine('unkeyed', name=name)}", ssh.get("hop_hint") or "")
    if kind == "hop":
        # Through the Proxmox host: the hop's own words, never the VM's (the engine's recheck).
        return (f"not read: {one_line(said, 240)}", ssh.get("hop_hint") or "")
    if kind == "changed" and settings.get("key_holder"):
        return FILED_CHANGED.format(address=address, name=name, alias=alias or address), ""
    if kind == "changed":
        forget = f"ssh-keygen -R {alias} -f {settings.get('known_hosts')}" if alias else f"ssh-keygen -R {address}"
        if settings.get("lines"):
            known = settings.get("known_hosts")
            forget = f"put the new one in place of the old on the line that begins {alias} in {known}"
        if machine:
            from ..schema import printer
            from . import lines

            deploy = printer.line("deploy", {"names": [str(name)]}, refused=False, host_flag="")
            return (
                _for_machine("changed", name=name, address=address),
                _for_machine("changed_way", name=name, way=lines.REKEY_WAY.format(deploy=deploy)),
            )
        # On aw's road a VM keeps its host keys over a rename once its drop-in is written (card F22; X42 saw it).
        kept = " before a configure or its image set it to keep its keys" if settings.get("lines") else ""
        renamed = f"renamed{kept}"
        return (
            f"not read: the SSH host key at {address} is not the one this machine holds for {name}. {name} was"
            f" {renamed}, another machine answers at that address, or another VM has its identity (a backup restored"
            " without --unique)",
            f"find out which first. If {name} was {renamed}, its host keys are new: {forget}, then {configure}",
        )
    if kind == "unknown":
        # aw's road, which the settings' lines are, has no key of before 2.6 to carry over.
        carried = (
            ""
            if settings.get("lines")
            else ". Nothing here has connected to it since its key was filed under its identity:"
            f" aw deploy {name} --only ssh-config{on} carries over one this machine kept by its address before 2.6"
        )
        return (
            f"not read: this machine holds no SSH host key for {name} ({held}), and status adds none{carried}",
            "" if machine else f"{configure} takes a new VM's key, as every run does",
        )
    # By a jump it is given, ssh's words are the jump's as much as the VM's, and the route is none of the project's:
    # said, with where such a jump comes from - one exported for another command reads as any other.
    jump = ssh.get("jump") or ""
    if jump:
        return (
            f"not read: SSH to {address} by a jump of its own, {one_line(jump, 80)}, failed: {one_line(said, 120)}",
            printed_line(settings, "jump", ""),
        )
    console = _for_machine("check", name=name) if machine else f"check {name} in Proxmox's console"
    # Through the hop, a time-out is the VM's answer coming too late - status's own limit or ssh's - over a link that
    # may be slow, never its address dialled from here.
    hop = settings.get("hop_label") if ssh.get("via") else ""
    if kind == "timeout" and hop:
        return (
            f"not read: through {hop}, it did not answer in time: {one_line(said, 120)}",
            "over a slow link to the Proxmox host a read can take longer than status waits: "
            + printed_line(settings, "status_one", f"aw status {name}{on}", name)
            + f" again, then {console}",
        )
    # Straight to its address with a Proxmox host to go through: the setting that would, as the playbooks say it.
    direct = routes.vm_unanswered({"route": "direct"}, "", "") if settings.get("direct_route") and not machine else ""
    if kind == "timeout":
        return (f"not read: it did not answer SSH at {address}", f"{console}. {direct}" if direct else console)
    if kind == "refused":
        return (
            f"not read: it refused SSH at {address}: sshd is not running there",
            console,
        )
    if kind == "denied" and settings.get("key_holder"):
        from .. import sessions
        from ..guest import reader

        account = user if machine else reader.ACCOUNT
        # The workspace as configure computes it (empty: one in the VM user's home), a relative one refused as there.
        folder = sessions.projects_dir(ssh.get("projects_dir"), "")
        why = "" if machine else reader.unreadable(user, folder)
        if why:
            return READ_UNTAKEN.format(user=user, name=name, why=why), ""
        way = READ_DENIED_WAY["machine" if machine else "vm"]
        return READ_DENIED.format(account=account), way.format(configure=configure, account=account, name=name)
    if kind == "denied":
        return (
            f"not read: it refused this machine's SSH key as {user}",
            _for_machine("denied", user=user, name=name) if machine else printed_line(settings, "keys", ""),
        )
    return (
        f"not read: SSH to {address} failed: {one_line(said, 160)}",
        direct if NO_ROUTE_RE.search(str(said)) else "",
    )


def _when(stamp: object, now: float) -> str:
    """How long ago systemd's timestamp (\"Sat 2026-10-25 10:02:11 UTC\") was, or "" when it cannot be read."""
    try:
        moment = datetime.strptime(" ".join(str(stamp).split()[1:3]), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""
    if str(stamp).split()[-1] not in ("UTC", "GMT"):
        return ""
    return ago(now - moment.replace(tzinfo=UTC).timestamp()).replace(" ago", "")


def remote_control(claude: Part, now: float) -> tuple[str, str]:
    """Remote Control as one state, ("running" | "down" | "waits" | "stopped" | "not-set-up" | "off"), and its words."""
    if not claude.get("remote_control_wanted"):
        return "off", "off: API key" if claude.get("api_key") else "off"
    service = claude.get("service") or {}
    path = claude.get("path_unit") or {}
    load, active, sub = service.get("LoadState"), service.get("ActiveState"), service.get("SubState")
    if load in (None, "", "not-found"):
        return "not-set-up", "not set up"
    since = _when(service.get("StateChangeTimestamp"), now)
    if active == "active" and sub == "running":
        return "running", "running" + (f" {since}" if since else "")
    restarts = str(service.get("NRestarts") or "0")
    if active == "failed" or sub == "auto-restart" or (active == "activating" and restarts != "0"):
        said = "down" + (f" {since}" if since else "")
        if restarts not in ("", "0"):
            said += f", {plural(int(restarts), 'restart')}" if restarts.isdigit() else ""
        return "down", said
    if path.get("ActiveState") == "active":
        return "waits", "waits for the login"
    return "stopped", "stopped"


def _ssh_items(vm: Part, settings: Part, live: bool, now: float) -> list[Record]:
    """The attention items of what was read of a VM over SSH, each role's own line among them."""
    items: list[Record] = []
    name = vm.get("name")
    add = functools.partial(_add, items, name)
    machine = _is_machine(vm)
    on = _host_flag(settings)
    ssh_config = printed_line(settings, "ssh_config", aliases_line(on))
    claude_code = printed_line(settings, "claude_code", f"aw deploy {name} --tags claude_code{on}", name)
    tailscale_line = printed_line(settings, "tailscale", f"aw deploy {name} --tags tailscale{on}", name)
    if machine:
        # §16.3
        claude_code = tailscale_line = printed_line(settings, "configure", f"aw deploy {name} --only configure", name)
    ssh = vm.get("ssh")
    if not vm.get("needs_ssh"):
        return items
    # Through the Proxmox host, what a person's own ssh needs for the VM beyond its address: -J and the host.
    via = f" {(ssh or {}).get('via')}" if (ssh or {}).get("via") else ""
    if ssh is None:
        if not live:
            add("unread", "not read over SSH: the run ended before it was")
        return items
    if ssh.get("unreachable"):
        add("unread", *_ssh_refusal(vm, ssh, settings))
        return items
    # The VM user's keys against vm_ssh_public_keys: aw status's alone (found.py's keys_found).
    keys = ssh.get("keys")
    said = keys.get("sshd_said") if isinstance(keys, dict) else None
    if said:
        add("unread", sshd_unasked(str(said)))
    if isinstance(keys, dict) and keys.get("unread"):
        add("unread", f"its account's authorized keys were not read: {keys['unread']}")
    elif isinstance(keys, dict) and keys.get("missing"):
        missing = [str(one) for one in keys["missing"]]
        listed = (
            f"{len(missing)} keys of vm_ssh_public_keys are" if len(missing) > 1 else "a key of vm_ssh_public_keys is"
        )
        text = f"{listed} not on its account ({', '.join(missing)}): its configure puts them there"
        add("todo", text, printed_line(settings, "configure", "", name))
    unlisted = keys.get("unlisted") if isinstance(keys, dict) else None
    if isinstance(keys, dict) and unlisted:
        form = f"aw deploy {name} --only configure --remove-key <fingerprint>{on}"
        line = printed_line(settings, "remove_key", form, name)
        more, defaults = int(keys.get("unlisted_more") or 0), bool(keys.get("defaults")) and not said
        add("todo", unlisted_keys(list(unlisted), line, more, defaults))
    unread = ssh.get("unread") or {}
    # §16.3
    system_asked = not machine or _system_asked(settings)
    for part, said in (
        ("system", "its system"),
        ("claude", "Claude Code"),
        ("github", "gh"),
        ("tailscale", "Tailscale"),
        ("work", "its checkouts"),
    ):
        if unread.get(part) and (part != "system" or system_asked):
            add("unread", f"{said} was not read: {unread[part]}")
    system = ssh.get("system") if system_asked else None
    if system:
        if (system.get("unread") or {}).get("upgrades"):
            add("unread", f"apt's upgrades were not read: {system['unread']['upgrades']}")
        if system.get("reboot_required"):
            running, newest = system.get("kernel") or "", system.get("kernel_newest") or ""
            why = (
                f"kernel {short_kernel(newest)} is installed, {short_kernel(running)} runs"
                if newest and running and newest != running
                else f"{and_list(system.get('reboot_packages') or []) or 'an upgrade'} asks for one"
            )
            busy = []
            if system.get("claude"):
                busy.append(plural(system["claude"], "claude process", "claude processes"))
            # Each editor's windows, named as the editors list names it (the settings' editor_names), in its order.
            windows = system.get("editor_windows_by")
            windows = windows if isinstance(windows, dict) else {}
            for key, editor in (settings.get("editor_names") or {}).items():
                if windows.get(key):
                    busy.append(plural(windows[key], f"{editor or key} window"))
            text = f"waits for a reboot: {why}" + (
                f"; {and_list(busy)} {'is' if len(busy) == 1 and busy[0].startswith('1 ') else 'are'} open there"
                if busy
                else ""
            )
            if machine:
                add("todo", text, _for_machine("restart_busy" if busy else "restart"))
            else:
                add(
                    "todo",
                    text,
                    f"restart it from Proxmox once they are done, then {ssh_config}"
                    if busy
                    else f"restart it from Proxmox, then {ssh_config}",
                )
        if isinstance(system.get("security"), int) and system["security"] > 0:
            waits = "waits" if system["security"] == 1 else "wait"
            add(
                "todo",
                f"{plural(system['security'], 'security upgrade')} {waits} to be installed",
                f"{_ssh_to(vm, settings, via, terminal=True)} sudo apt-get upgrade",
            )
    claude = ssh.get("claude")
    if claude:
        if not claude.get("installed"):
            add("todo", "Claude Code is not installed", claude_code)
        elif not claude.get("api_key") and not claude.get("login_stored"):
            add(
                "todo",
                "not signed in. Run "
                + (claude.get("login_command") or f"aw login {name} --only claude{on}")
                + " to sign in from your machine: it opens the sign-in page and asks for the code the page shows.",
                source="claude_code",
            )
        state, said = remote_control(claude, now)
        unit = claude.get("unit") or "claude-remote-control"
        if state == "down":
            add(
                "problem",
                f"Remote Control is not running: {unit} is {said}",
                f"{_ssh_to(vm, settings, via)} journalctl -u {unit} -n 50, then {claude_code} starts it again",
            )
        elif state == "not-set-up":
            add("todo", "Remote Control is not set up", claude_code)
        elif state == "stopped" and claude.get("login_stored"):
            add(
                "todo",
                "Remote Control is stopped",
                f"{claude_code} starts it, or says what stops it",
            )
    github = ssh.get("github")
    if github:
        if github.get("unchecked"):
            add("unread", f"gh could not check its login with GitHub: {github.get('error')}")
        elif github.get("left") and github.get("line"):
            add("todo", github["line"], source="github_projects")
        if github.get("unnamed"):
            add("todo", github["unnamed"], source="github_projects")
    tailscale = ssh.get("tailscale")
    if tailscale and tailscale.get("enabled"):
        case = tailscale.get("case")
        if case == "check-daemon-down":
            add("problem", "tailscaled is not running", f"{tailscale_line} starts it")
        elif case == "check-no-package":
            add("todo", "Tailscale is not installed", f"{tailscale_line} installs it")
        elif case == "would-join":
            add(
                "todo",
                printed_line(settings, "tailscale_key", "Tailscale is not signed in"),
                tailscale_line,
            )
        elif tailscale.get("left") and tailscale.get("line"):
            add("todo", tailscale["line"], source="tailscale")
    return items


def _pool(settings: Part) -> str:
    """The project's pool, where the settings name one that is a pool's name; else ""."""
    pool = str(settings.get("pool") or "")
    return pool if proxmox_name(pool, "pool") else ""


def base_template(listing: Iterable[object], settings: Part) -> Part:
    """The guest the listing has at the base template's ID (template_vmid), whatever it is, as aw deploy judges that
    ID alone; with no ID given, a template of the person's own, the built template of its name. {} for none."""
    vmid = settings.get("template_vmid")
    entries = [entry for entry in listing if isinstance(entry, dict)]
    if vmid is None:
        return built_template(entries, settings.get("template_name"))
    return next((entry for entry in entries if entry.get("vmid") == vmid), {})


def _template_items(template: Part, on: str = "", settings: Part | None = None) -> list[Record]:
    """The template, when the next aw deploy rebuilds it: it differs from what its settings would build, and
    proxmox_template_rebuild leaves rebuilding on. Kept as it is, it is only said on its line. settings give its lines
    where they give them printed (printed_line)."""
    settings = settings or {}
    drift = template.get("drift") or []
    if template.get("missing") or not drift or not template.get("rebuild", True):
        return []
    deploy = printed_line(settings, "deploy_all", "aw deploy")
    text = (
        f"the template {template.get('name')} differs from its settings ({'; '.join(drift)}), so the next {deploy}"
        " rebuilds it, over root SSH"
    )
    rebuilds = printed_line(settings, "template", f"aw deploy --only template{on}")
    return [_item("todo", "template", text, f"{rebuilds} rebuilds it now")]


def _stopped_by_agents(vms: Sequence[Part], settings: Part) -> list[Record]:
    """The stopped VMs agents' runs made, which turn themselves off when idle, as one thing to do with the one destroy
    line that deletes them all. Said under two words, which no VM's name can be, so that no page links it to a VM."""
    stopped = [str(vm.get("name")) for vm in vms if vm.get("made_by_agent") and vm.get("state") == "stopped"]
    if not stopped:
        return []
    names = ",".join(stopped)
    line = printed_line(settings, "destroy", f"aw destroy {names}{_host_flag(settings)}", names)
    text = f"stopped, as an idle VM of an agent's is: {and_list(stopped)}. Delete what you are done with"
    return [_item("todo", "agents' VMs", text, line)]


def _storage_items(storages: Iterable[Part]) -> list[Record]:
    items: list[Record] = []
    for s in storages:
        used, total = s.get("used"), s.get("total")
        if isinstance(used, (int, float)) and total:
            fill, level = _full(used, total)
            if level:
                _add(
                    items,
                    s["storage"],
                    level,
                    f"it is {fill:.0%} full ({fmt_gib(used)} of {fmt_gib(total)} GiB): as it fills, the VMs on"
                    " it get I/O errors",
                    "free space on it, or move disks off it",
                )
    return items


def _system_asked(settings: Part) -> bool:
    """Whether the run's sections ask a VM's system part (found.py's parts_wanted), which a machine's row reads under
    vms too: its items are said only where they do."""
    from . import found

    return "system" in found.parts_wanted(status_sections(settings.get("sections")))


def _listed_machine(vm: Record, parts: Part, ssh_wanted: bool, live: bool) -> Record:
    """A machine aw status reads over SSH alone (its kind "machine"): its row with none of a VM's Proxmox half, up where
    its probe reached it, its uptime and memory as the probe read them, its alias as its reader found it
    (docs/architecture/engine/3-cli.md §16.3). ssh_wanted: whether the sections read it (status_listed_read)."""
    ssh = parts.get("ssh")
    system = (ssh or {}).get("system") or {}
    memory = system.get("memory") or {}
    counted = isinstance(memory.get("total"), int) and isinstance(memory.get("available"), int) and memory["total"]
    vm.update(
        api=None,
        state="running" if (ssh or {}).get("reached") else "unknown",
        uptime=system.get("uptime"),
        root=None,
        os=None,
        drift=None,
        alias=vm.get("alias"),
        created_ago="",
        min_mem=None,
        pending_api=False,
        ssh=ssh,
        needs_ssh=ssh_wanted,
        pending_ssh=live and ssh_wanted and ssh is None,
        mem_used=memory["total"] - memory["available"] if counted else None,
        mem_total=memory["total"] if counted else None,
        mem_source="guest",
        unfinished=bool((ssh or {}).get("unfinished")),
    )
    return vm


def status_report(
    found: Json, read_at: object = "", now: float | None = None, live: bool = False, commands: int = FIELD_LIMIT
) -> Record:
    """The report's model, from what every host found: localhost's ``fleet``, and each VM's parts by its name.

    ``found`` is {host: status_found}. With ``live``, a VM's part not read yet is pending rather than "not read",
    and nothing is ranked: the model of a frame drawn while the run goes on. ``commands`` is how long a command is
    kept (status_clean's, the engine's Run.commands): whole on aw's road."""
    now = time.time() if now is None else now
    found = status_clean(found or {}, commands=commands)
    read_at = one_line(str(read_at or ""), FIELD_LIMIT)
    fleet = (found.get("localhost") or {}).get("fleet") or {}
    settings = dict(fleet.get("settings") or {})
    # The settings name the editor set, resolved, for the line under ACCESS: a fleet without its name is a bug to
    # fail on, never a line that says "None". Before the fleet is found there is no line to say it on.
    if fleet and not settings.get("editor_name"):
        raise ValueError("the fleet's settings name no editor: the settings give editor_name")
    sections = status_sections(settings.get("sections"))
    aliases = fleet.get("aliases")
    settings["aliases_enabled"] = aliases is not None
    # The fleet as the listing alone has it: a VM's address is still being read, so a running VM may yet be read.
    fleet_pending = bool(live and fleet.get("pending"))
    proxmox = dict(fleet.get("proxmox") or {})
    ssh_wanted = status_needs_ssh(sections)
    template = dict(fleet.get("template") or {})
    if template.get("built"):
        template["built_ago"] = ago(now - template["built"])
    vms = []
    for listed in fleet.get("vms") or []:
        vm = dict(listed)
        if vm.get("kind") == "machine":
            vms.append(_listed_machine(vm, found.get(vm.get("name")) or {}, status_listed_read(sections), live))
            continue
        parts = found.get(vm.get("name"), {}) if vm.get("read") else {}
        api = parts.get("api")
        vm["api"] = api
        vm["state"] = (api or {}).get("state") or vm.get("status")
        if api:
            for key in ("uptime", "cpu", "mem", "maxmem"):
                if api.get(key) is not None:
                    vm[key] = api[key]
        vm["root"] = (api or {}).get("root")
        vm["os"] = (api or {}).get("os")
        vm["drift"] = parts.get("drift")
        vm["alias"] = (vm.get("name") in aliases) if aliases is not None and vm.get("name") else None
        created = vm.get("created")
        if created and template.get("ctime") and created == template.get("ctime"):
            created = None
        vm["created_ago"] = ago(now - created) if created else ""
        balloon = vm.get("config", {}).get("balloon")
        memory = vm.get("config", {}).get("memory")
        vm["min_mem"] = (
            int(balloon) * 1024**2
            if balloon not in (None, "") and memory and int(balloon) < int(memory) and int(balloon) > 0
            else None
        )
        vm["pending_api"] = live and vm.get("read") and api is None
        # Read over SSH where a section needs it, and the listing shows the VM running with an address.
        vm["ssh"] = parts.get("ssh")
        vm["needs_ssh"] = bool(
            ssh_wanted and vm.get("read") and vm.get("status") == "running" and (vm.get("address") or fleet_pending)
        )
        vm["pending_ssh"] = live and vm["needs_ssh"] and vm["ssh"] is None
        # Memory in use as the VM counts it, where it was read over SSH: Proxmox's own figure counts the page cache
        # as used, which on a live VM was twice the VM's MemTotal - MemAvailable. Proxmox's otherwise.
        memory = ((vm["ssh"] or {}).get("system") or {}).get("memory") or {}
        if isinstance(memory.get("total"), int) and isinstance(memory.get("available"), int) and memory["total"]:
            vm["mem_used"], vm["mem_total"], vm["mem_source"] = (
                memory["total"] - memory["available"],
                memory["total"],
                "guest",
            )
        else:
            vm["mem_used"], vm["mem_total"], vm["mem_source"] = vm.get("mem"), vm.get("maxmem"), "proxmox"
        vms.append(vm)
    items: list[Record] = []
    if proxmox.get("unread"):
        _add(items, "proxmox", "unread", proxmox["unread"], _proxmox_way(settings))
    # Through the Proxmox host: a hop that could not be used, once, the VMs then each not read for its sake.
    if settings.get("hop_said") and ssh_wanted:
        _add(items, "proxmox", "problem", settings["hop_said"], settings.get("hop_hint", ""))
    for name in fleet.get("unmatched") or []:
        nameless = fleet.get("nameless") or []
        text = f"no VM tagged {settings.get('tag', 'agent-warehouse')} is named {name}"
        if nameless:
            vmids = ", ".join(str(n.get("vmid")) for n in nameless)
            text += f"; Proxmox lists {plural(len(nameless), 'VM')} without a name, on a node that is down: {vmids}"
        lists = printed_line(settings, "status", "aw status") + " lists every VM this project created"
        _add(items, name, "unread", text, lists)
    for vm in vms:
        items += _vm_items(vm, settings, live)
        items += _ssh_items(vm, settings, live, now)
    items += _stopped_by_agents(vms, settings)
    items += _storage_items(fleet.get("storages") or [])
    items += _template_items(fleet.get("template") or {}, _host_flag(settings), settings)
    # Two VMs of one name each say the same thing about it: once is enough.
    seen = set()
    items = [it for it in items if (key := (it["level"], it["vm"], it["text"])) not in seen and not seen.add(key)]
    order = {level: i for i, level in enumerate(LEVELS)}
    vm_order = {vm.get("name"): i for i, vm in enumerate(vms)}
    items.sort(key=lambda it: (order[it["level"]], vm_order.get(it["vm"], -1)))
    counts = {level: sum(1 for it in items if it["level"] == level) for level in LEVELS}
    exit_code = 2 if counts["unread"] else 1 if counts["problem"] else 0
    nodes = proxmox.get("nodes") or []
    if proxmox.get("unread"):
        title = f"agent-warehouse  {read_at}"
    else:
        machines = sum(1 for vm in vms if vm.get("kind") == "machine")
        what = (
            ", ".join(settings.get("names"))
            if settings.get("names")
            else "no VMs"
            if not vms
            else plural(len(vms) - machines, "VM") + (f", {plural(machines, 'machine')}" if machines else "")
        )
        version = f", Proxmox VE {proxmox['version']}" if proxmox.get("version") else ""
        title = f"agent-warehouse  {read_at} · {', '.join(nodes)}{version} · {what}"
    return {
        "exit": exit_code,
        "read_at": read_at,
        "live": bool(live),
        "fleet_pending": fleet_pending,
        "sections": sections,
        "title": title,
        "proxmox": proxmox,
        "vms": vms,
        "others": fleet.get("others") or {},
        "storages": fleet.get("storages") or [],
        "capacity": fleet.get("capacity") or [],
        "template": template,
        "goldens": fleet.get("goldens") or {"count": 0, "building": []},
        "attention": items,
        "counts": counts,
        "settings": {
            k: settings.get(k)
            for k in (
                "names",
                "tag",
                "tailscale_enabled",
                "vpn",
                "tailscale_off",
                "nic",
                "aliases_enabled",
                "vm_user",
                "editor",
                "editor_name",
            )
        },
        "now": now,
    }
