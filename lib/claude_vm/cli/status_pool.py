"""aw status's reader of the fleet: the pool's members and each one's record, where 2.x's status read a tag
(docs/architecture/engine/4-engine.md §16.4).

aw status's entry (cli/status.py) hands `Pool` to the status engine (lib/claude_vm/status/engine.py's run) as the reader
of the fleet, beside status_inputs' loader. Every read is a GET of the host's own client (`ask`, pve/client.py), and the
model's functions make the report as they stand; what this reader says beyond them is a function of its own, added
beside the old output, never a change to an old function's text.

**What is the fleet's.** The pool's members (GET /pools?poolid=, type qemu), each one's configuration read once, before
the VMs are drawn, and judged by pve/ownership.py's one rule (`Member.read`, `refusal`), with the other members that
carry its UUID as its twins, so that status and every changing verb never part. Only a member the rule passes is a VM
of the report; one it refuses is not this fleet's and is said in one line: one with no record of this engine's in a
fixed sentence (this reader reads no tag), with the destroy line that deletes it under destroy_allow_unrecorded, any
other in the rule's own sentence. A member whose configuration the token may not read is said as not read, never as
failed. A member on a node that is down cannot be read, so it is never judged and never a VM of the report: one line
says so. Every other member's configuration is read, a template's too, and the twins are found among them all by
pve/ownership.py's twins, the engine's rule. A template is never a VM of the report, nor a golden image's build VM.

**The record** gives whether its first deploy finished (its stage), its own list of repositories, whether it joined the
tailnet before, and whether it was made with a size of its own (engine/record.py's `Record.sized`), against which its
size is never drift; its mark that an agent's run made it, each JSON row's made_by_agent, which the agents' server
counts against agents_vm_cap (cli/mcp_runs.py); and the settings a run switched off for it, which its later runs keep,
each JSON row's switched_off. Drift is the three kinds the design names: an observed difference
(status's own), a deep diff (deploy --check's, card G20), and an unapplied change, whose digests differ (the record's
against guest/desired.py's of the settings and code now, `desired` given), said with the line that applies it, and "not
known" while the record keeps no digest to compare (card F28). The template is the guest at proxmox_template_vmid
alone, as aw deploy judges it, by pve/template.py's `listed` and `judge`, on the engine's record, never another notes
line.

**Lines.** Every command a line names says aw: the model's and Tailscale's through the program they are given, and
each of this module's through the printer (schema/printer.py), a whole line or a sentence `said` writes. New lines: a
member not this fleet's; a VM whose record names another computer's run, a run from <computer> since <time> (card
G22), or a job alone this computer has no record of, which a run on another computer left; a job of this computer's
that ended without its outcome (lost); a VM this computer has filed no host key for, whose SSH sections are not read,
since status takes none, and which the first run that reaches it from here files, or, where its record says one was
filed before, the line that computer's file holds; the pool's mark where it refuses this computer's changes
(fleet/mark.py's one rule), or where this computer's record is behind it (fleet/mode.py's behind), and at a control
VM's own read (given's own, card L66) where the mark and its own record do not both name it (mark.at_control), and
a VM its key holder files no key for said with no command, since none it runs files one; the node's other
VMs not read under proxmox_audit_scope: pool. A storage's figure of its disks says what it counts where it counts less
than every VM's.

**The other VMs' disks.** Under proxmox_audit_scope: node a storage lists a VM's disk only where the token holds
VM.Config.Disk on it, which the grant on /vms (VM.Audit) does not give: so of each VM outside the pool its configuration
is read (VM.Audit gives that), after every read of the fleet's and only where the storage or capacity section is asked
for, and of it only each disk's storage and size are kept, made an entry of that storage's content, so that the model
counts the storage's figure as it does. The figure is then a floor: an unused disk names no size, and a volume no
configuration names (a deleted VM's, a snapshot's state) is never seen. Under pool they are not read at all.

**The listed machines** (`Listed`): the machines machines.yml lists are read beside the fleet's VMs, over SSH alone, by
the probe a VM is read by, each a row of kind "machine" after the VMs', with none of a VM's Proxmox half (every such key
null), and each VM's row of kind "vm". One the pool also lists by name is machines.yml's one refusal
(fleet/machines.py's load, as every verb asks it), said in place of them all. A machine whose host key this computer has
not filed under its identity is never dialled, and says so with its deploy line. `Hostless` reads them where no
Proxmox host is read at all: a fleet with none, every name a machine's, or the machines' own read beside every host's.

It writes nothing: the engine writes its cache, the run's log and ssh's sockets. Standard library, pve/, the fleet's
mark, mode, record and machines.yml's reader, the transport's error, runs/job.py, runs/computer.py's read, schema/,
ssh/hostkeys.py and text.py: none of claude_vm.engine, status/, pydantic, Ansible or the MCP SDK (card G15's
boundary, tests/unit/test_aw_cli_imports.py).
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from claude_vm.fleet import machines as machines_file
from claude_vm.fleet import mark, mode
from claude_vm.fleet.record import FleetRecord
from claude_vm.pve import answers, ownership, template
from claude_vm.pve import client as pve
from claude_vm.pve import record as block
from claude_vm.runs import computer
from claude_vm.runs import job as jobs
from claude_vm.schema import printer, switches
from claude_vm.schema.words import Line
from claude_vm.ssh import hostkeys
from claude_vm.text import one_line, plural
from claude_vm.vendors.transport import TransportError

# The levels of an item, worst first, and the exit each gives, as status's model ranks them (status/model.py's LEVELS
# and status_report's exit): held equal by tests/unit/test_aw_status_pool.py.
LEVELS: Final = ("unread", "problem", "todo")
EXIT_OF: Final = {"unread": 2, "problem": 1}
GET_SECONDS: Final = 10.0
# §16.3
CERTIFICATE_WAYS: Final = {
    **dict.fromkeys(pve.MISNAMED, "proxmox_misnamed"),
    pve.EXPIRED: "proxmox_expired",
    pve.NOT_YET_VALID: "proxmox_clock",
}
# A VM's disks in its configuration: each bus's numbered slots, and the EFI and TPM disks.
DISK_KEY: Final = re.compile(r"(?:scsi|virtio|sata|ide)[0-9]+|efidisk0|tpmstate0")
# A disk's storage and size in its configuration's value (local-lvm:vm-9013-disk-0,size=32G): its volume's storage, the
# first item's part before its colon, and its size= in K, M, G or T.
VOLUME: Final = re.compile(r"([^:,=]+):[^,]*")
SIZE: Final = re.compile(r"(?:^|,)size=([0-9]+(?:\.[0-9]+)?)([KMGT])(?:,|\Z)")
# The sections whose rows count a storage's disks or the node's guests: only they read the other VMs' configurations.
COUNTING: Final = frozenset({"storage", "capacity"})
# The key the document gains beside read_at and now: a control VM's age of what it shows, here the run's own
# time, since nothing is older than the run.
KNOWN_AT: Final = "known_at"
# What a VM's row says of an unapplied change: none, one, or not known while its record keeps no digest (card F28).
NOT_KNOWN: Final = "not known"
UNAPPLIED: Final = ("no", "yes")
CHANGED_SINCE: Final = (
    "the settings or layer 1's code changed since {name} last converged, so its system layer is not what they make it:"
    " the line beside this converges it"
)
# What a storage's figure counts, where it counts less than every VM's.
FLOOR: Final = "a floor: the VMs outside the pool are counted by their configurations, so a disk none names is not"
POOL_ALONE: Final = "its disks' figure counts the pool's guests alone (proxmox_audit_scope: pool)"
VPN: Final = "vpn"
REMOTE_CONTROL: Final = "claude_code_remote_control"
NOTHING: Final[dict[str, object]] = {"count": 0, "vcpus": 0, "mem": 0, "running": 0, "nodes": []}
# §16.3
KINDS: Final = ("vm", "machine")
UNKEYED: Final = "no host key of {name} is filed here and status takes none, so its SSH sections are not read"
# §16.11
UNFILED: Final = "the controller's key holder files no host key of {name}, so its SSH sections are not read"
UNREADER: Final = "the controller does not read {user} on {name} ({why}), so it was handed over unread"


@dataclass
class _Read:
    """What was read of one member: its entry, its record's fields where the rule passed it, and why not."""

    entry: dict[str, Any]
    fields: Mapping[str, Any] = field(default_factory=dict)
    refused: str = ""


def _plain(text: object, limit: int = 120) -> str:
    return one_line(str(text or ""), limit)


def _item(level: str, vm: str, text: str, command: str = "") -> dict[str, str]:
    """An item of the report's attention, in the model's shape (status/model.py's _item)."""
    return {"level": level, "vm": vm, "source": "status", "subject": vm, "text": text, "command": command}


def _unsent(path: str) -> dict[str, Any]:
    """Hostless' GET, never sent: a run that reads no Proxmox host reads no path of one."""
    return {"status": -1, "msg": "", "unread": "this run reads no Proxmox host", "way": ""}


def _behind(comment: str, ours: FleetRecord) -> str | None:
    """mode.behind's line for the pool's comment, where this computer's record is behind its mark; None where it is
    not, or where the comment cannot be read, which mark.refusal says."""
    try:
        return mode.behind(ours, mark.parse(comment))
    except mark.Refused:
        return None


def _json(value: Any) -> Any:
    """A read's frozen data as JSON gives it, which the engine and the model read: dicts and lists."""
    if isinstance(value, Mapping):
        return {key: _json(one) for key, one in value.items()}
    return [_json(one) for one in value] if isinstance(value, tuple) else value


def _data(result: Mapping[str, Any]) -> Any:
    body = result.get("json") if isinstance(result, Mapping) else None
    return body.get("data") if isinstance(body, Mapping) else None


def disks(config: Mapping[str, Any]) -> list[tuple[str, int]]:
    """Each disk of a VM's configuration on a storage, as (storage, size in bytes): its disk keys alone, a CD-ROM's and
    one that names no size none, and nothing else of the configuration."""
    found = []
    for key, value in config.items():
        text = str(value or "")
        volume, size = VOLUME.match(text), SIZE.search(text)
        if not DISK_KEY.fullmatch(str(key)) or "media=cdrom" in text or volume is None or size is None:
            continue
        found.append((volume[1], int(float(size[1]) * 1024 ** ("KMGT".index(size[2]) + 1))))
    return found


def _not_templates(entries: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The entries that are no template."""
    return [entry for entry in entries if not int(entry.get("template") or 0)]


class Listed:
    """The machines machines.yml lists, read over SSH alone beside the fleet's VMs: see the module's docstring. given is
    what cli/status_inputs.py's listed gives."""

    def __init__(self, given: Mapping[str, Any]) -> None:
        self.home = given["home"]
        self.known_hosts = str(given["known_hosts"])
        self.machines: list[Mapping[str, Any]] = list(given["machines"])
        self.refused = str(given["refused"])
        self.own = given.get("own") is True
        self.left = str(given.get("left") or "")
        self.ways = [str(one) for one in given.get("ways") or ()]

    def against(self, vms: Sequence[str]) -> None:
        """The machines held to the names of the VMs a pool lists: machines.yml's refusal in their place where one
        carries a VM's name."""
        if not self.machines:
            return
        try:
            machines_file.load(self.home, vms=tuple(vms))
        except machines_file.Refused as error:
            self.machines.clear()
            self.refused = str(error)

    def listed(self) -> list[dict[str, Any]]:
        """Each machine as the engine reads it (its Reader.listed): how it is reached, what is known of it, and why it
        is not dialled, with the way on, where it is not."""
        found = []
        for one in self.machines:
            refused, way = self._unkeyed(one)
            name = str(one["name"])
            found.append(
                {
                    "name": name,
                    "how": one["reach"],
                    "vm": one["vm"],
                    "key": f"{name}/machine",
                    "refused": refused,
                    "way": way,
                    "refusal": "unkeyed" if way else "hop",
                }
            )
        return found

    def _unkeyed(self, one: Mapping[str, Any]) -> tuple[str, str]:
        if self.own:
            from claude_vm.guest import reader

            folder = str((((one.get("vm") or {}).get("asked") or {}).get("work") or {}).get("dir") or "")
            why = reader.unreadable(str(one["user"]), folder if folder.startswith("/") else "/")
            if why:
                return UNREADER.format(user=_plain(str(one["user"])), name=_plain(one["name"]), why=why), ""
        try:
            filed = bool(hostkeys.kept(self.known_hosts, str(one["identity"])))
        except hostkeys.Refused as refused:
            return f"{one_line(str(refused), None)}, so its SSH sections are not read", ""
        if filed:
            return "", ""
        if self.own:
            return UNFILED.format(name=_plain(one["name"])), ""
        files = printer.line("deploy", {"names": [str(one["name"])]}, refused=False, host_flag="")
        return UNKEYED.format(name=_plain(one["name"])), files

    def rows(self, fleet: dict[str, Any]) -> dict[str, Any]:
        """The fleet with a row for each machine after its VMs' (the engine's Reader.machines), none of them a name the
        model found no VM of."""
        if "vms" not in fleet or not self.machines:
            return fleet
        names = {str(one["name"]).lower() for one in self.machines}
        fleet = dict(fleet)
        fleet["vms"] = [*fleet["vms"], *map(self._row, self.machines)]
        if fleet.get("unmatched"):
            fleet["unmatched"] = [one for one in fleet["unmatched"] if str(one).lower() not in names]
        return fleet

    @staticmethod
    def _row(one: Mapping[str, Any]) -> dict[str, Any]:
        unknown = dict.fromkeys(("vmid", "node", "status", "cpu", "vcpus", "mem", "maxmem", "uptime", "maxdisk"))
        made = dict.fromkeys(("unfinished", "config", "created", "made_by_agent", "unapplied"))
        return {
            "name": one["name"],
            "kind": KINDS[1],
            **unknown,
            **made,
            "address": one["address"],
            "user": one["user"],
            "port": one["port"],
            "key_alias": one["identity"],
            "automation": "",
            "push": False,
            "switched_off": [],
            "alias": one.get("alias"),
            "own_repos": one["repos"],
            "read": True,
            "skipped": "",
        }

    def said(self) -> list[dict[str, str]]:
        """machines.yml's refusal, where it was refused, as the report's one line for the machines; else the retire's
        line for the machines still on its list (mode.left, card L25e), where there is one, and the way off of each the
        export's machines.yml alone lists (mode.joined, card L98b)."""
        if self.refused:
            return [_item("unread", "machines", _plain(self.refused, 400))]
        left = [self.left] if self.left else []
        return [_item("problem", "machines", _plain(one, 800)) for one in (*left, *self.ways)]


class Hostless:
    """The reader of a run that reads no Proxmox host, the listed machines alone (the engine's Reader, its
    reads_proxmox false): see the module's docstring."""

    def __init__(self, listed: Listed) -> None:
        self.machines_yml = listed

    def sends(self) -> Callable[[str], dict[str, Any]]:
        """The GET the engine asks every reader for, which it never sends here (reads_proxmox false, no Proxmox made):
        every path unread."""
        return _unsent

    def members(self, run: Any, api: Any, data: Sequence[Any], waited: Any) -> None:
        return None

    def ready(self, item: Mapping[str, Any]) -> None:
        return None

    def later(self, run: Any, requested: Sequence[Mapping[str, Any]]) -> list[dict[str, object]]:
        return []

    def joined(self, run: Any, entry: Mapping[str, Any]) -> bool:
        return False

    def settled(self, run: Any, given: Mapping[str, Any], entry: Mapping[str, Any]) -> Mapping[str, Any]:
        return given

    def unkeyed(self, run: Any, name: str, how: Mapping[str, Any], key_alias: str) -> tuple[str, str]:
        return "", ""

    def wanted(self, run: Any, vm_settings: Mapping[str, Any], entry: Mapping[str, Any], config: Any) -> dict[str, Any]:
        return {}

    def contents(
        self, run: Any, contents: list[dict[str, Any]], results: Sequence[Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        return contents

    def fleet(self, run: Any, fleet: dict[str, Any], results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        return fleet

    def reads_proxmox(self) -> bool:
        return False

    def listed(self, run: Any) -> list[dict[str, Any]]:
        return self.machines_yml.listed()

    def machines(self, run: Any, fleet: dict[str, Any]) -> dict[str, Any]:
        return self.machines_yml.rows(fleet)

    def report(self, run: Any, report: dict[str, Any]) -> dict[str, Any]:
        """The finished report of the machines alone: titled by them, machines.yml's refusal said where it was refused,
        ranked, counted and ended as Pool's."""
        report = finished(dict(report), self.machines_yml.said())
        names = ", ".join(map(str, run.names)) or plural(len(report["vms"]), "machine")
        report["title"] = f"agent-warehouse  {report.get('read_at') or ''} · {names}"
        return report


class Pool:
    """The reader of the fleet aw status hands status's engine: see the module's docstring. given is what
    cli/status_inputs.py's load gives under "pool", and listed the machines read beside the pool's VMs."""

    def __init__(self, given: Mapping[str, Any], listed: Listed | None = None) -> None:
        self.machines_yml = listed or Listed({"home": None, "known_hosts": "", "machines": [], "refused": ""})
        self.client: pve.Proxmox = given["client"]
        self.ours: FleetRecord | None = given["fleet"]
        self.pool = str(given["pool"])
        self.scope = str(given["scope"])
        self.base: template.Base = given["base"]
        self.want: Mapping[str, str] = given["want"]
        self.custom = bool(given["custom"])
        self.seed = bool(given["seed"])
        self.known_hosts = str(given["known_hosts"])
        self.jobs = str(given["jobs"])
        self.vault_keys: frozenset[str] = given["vault_keys"]
        self.host = str(given["host"])
        self.host_flag = str(given["host_flag"])
        self.own = given.get("own") is True
        self.controller = str(given.get("controller") or "")
        self.desired: Callable[..., str] | None = given.get("desired")
        self.taken: frozenset[str] = given.get("taken") or frozenset()
        self.read: dict[int, _Read] = {}
        self.configs: dict[int, dict[str, Any]] = {}
        self.listing: list[dict[str, Any]] = []
        self.members_of: set[int] = set()
        self.said: list[dict[str, str]] = []
        self.counted_outside = False

    def sends(self) -> Callable[[str], dict[str, Any]]:
        return self.ask

    def ask(self, path: str) -> dict[str, Any]:
        """GET path, its query with it, by the host's client: the result's status and JSON, or why there is none (msg);
        and where nothing of the host can be read for it, that reason whole (unread) and its way's key (way)."""
        where, _, query = path.partition("?")
        try:
            found = self.client.read(where, dict(urllib.parse.parse_qsl(query)), deadline=GET_SECONDS)
        except pve.Denied as error:
            return {"status": error.status, "msg": f"HTTP Error {error.status}"}
        except pve.Refused as error:
            return {"status": error.status, "msg": f"HTTP Error {error.status}: {error.reason}"}
        except pve.Unverified as error:
            way = CERTIFICATE_WAYS.get(error.code, "proxmox_certificate")
            why = f"Proxmox's certificate did not verify: {error.reason}"
            return {"msg": error.reason, "unread": why, "way": way}
        except pve.TooOld as error:
            return {"msg": str(error), "unread": str(error), "way": ""}
        except (pve.ProxmoxError, TransportError, ValueError) as error:
            return {"msg": _plain(error, 400)}
        return {"status": 200, "json": {"data": _json(found.data)}}

    # --- which VMs are the fleet's -------------------------------------------------------------------------------
    def members(self, run: Any, api: Any, data: Sequence[Any], waited: Any) -> list[dict[str, Any]] | None:
        """The pool's members the one rule passes, each as the listing has it; each it refuses said. None, said by
        run.unread, where the pool's members cannot be read."""
        self.listing = [one for one in data if isinstance(one, dict)]
        asked = {"kind": "pool", "path": f"pools?poolid={self.pool}&type=qemu"}
        answer = waited(api.later(asked))
        listed = _data(answer)
        pool = listed[0] if isinstance(listed, list) and listed and isinstance(listed[0], Mapping) else None
        if answer.get("status") != 200 or pool is None or not isinstance(pool.get("members"), list):
            run.unread(
                f"Proxmox did not list the members of pool {self.pool}: {_plain(answer.get('msg')) or 'no answer'}",
                printer.said(
                    "the fleet's VMs are its members, and init makes it and grants the token's role on it: {init}",
                    {"init": Line("init", {"host": self.host})},
                ),
            )
            return None
        comment = str(pool.get("comment") or "")
        if self.own:
            refused, late = (mark.refusal(comment, self.ours, self.controller) if self.ours else None), None
        else:
            refused = mark.refusal(comment, self.ours) if self.ours else None
            late = _behind(comment, self.ours) if self.ours else None
        parts = [refused.removeprefix("error: ")] if refused else []
        parts += [late] if late else []
        members = {
            key: one
            for one in pool["members"]
            if isinstance(one, dict) and one.get("type", "qemu") == "qemu" and isinstance(key := one.get("vmid"), int)
        }
        named = [str(one["name"]) for one in members.values() if isinstance(one.get("name"), str)]
        still = mode.left(self.ours, named) if self.ours else None
        parts += [still] if still else []
        if parts:
            self.said.append(_item("problem", "proxmox", _plain("; ".join(parts), 800)))
        self.members_of = set(members)
        by_vmid = {one.get("vmid"): one for one in self.listing}
        entries = {key: {**one, **by_vmid.get(key, {})} for key, one in members.items()}
        self.machines_yml.against([str(one["name"]) for one in entries.values() if one.get("name")])
        # A member on a node that is down cannot be read, so it is never judged, and is never a VM of the report: one
        # line says so. Every other member's configuration is read, a template's too, so that the twins are found among
        # them all as the engine finds them (pve/ownership.py's twins); a template is never a VM of the report.
        readable = {}
        for vmid, entry in entries.items():
            if entry.get("status", "unknown") != "unknown":
                readable[vmid] = entry
                continue
            self.said.append(
                _item(
                    "unread",
                    _plain(entry.get("name") or f"VMID {vmid}"),
                    f"it is a member of pool {self.pool} on a node that is down ({_plain(entry.get('node'))}): not"
                    " read, so not known to be this fleet's",
                )
            )
        asks = {
            vmid: api.later({"kind": "config", "vmid": vmid, "path": f"nodes/{entry.get('node')}/qemu/{vmid}/config"})
            for vmid, entry in readable.items()
        }
        read: dict[int, answers.VmConfig] = {}
        for vmid, asked_config in asks.items():
            result = waited(asked_config)
            self.configs[vmid] = result
            entry = readable[vmid]
            name = _plain(entry.get("name") or f"VMID {vmid}")
            # A template's own read is the template section's, which says what of it could not be read.
            said = not entry.get("template")
            if result.get("status") != 200:
                if said:
                    self.said.append(
                        _item(
                            "unread",
                            name,
                            f"it is a member of pool {self.pool} whose configuration the token may not read"
                            f" ({_plain(result.get('msg')) or 'no answer'}): not read",
                        )
                    )
                continue
            try:
                read[vmid] = answers.config(_data(result), str(entry.get("node")), int(vmid), run.fleet["nic"])
            except (answers.ProxmoxError, TypeError, ValueError) as error:
                if said:
                    why = f"its configuration could not be read: {_plain(error)}: not read"
                    self.said.append(_item("unread", name, why))
        twins = ownership.twins(read.values())
        owned = []
        for vmid, config in read.items():
            entry = readable[vmid]
            if entry.get("template") or config.template:
                continue
            member = ownership.Member.read(config, twins=twins.get(vmid, ()))  # noqa: TID251
            if ownership.image_vm(member):
                continue
            why = ownership.refusal(member)
            if why:
                self.said.append(self._not_ours(entry, member, why))
                continue
            self.read[vmid] = _Read(entry, block.parse(config.description) or {})
            owned.append(entry)
        return _not_templates(sorted(owned, key=lambda one: one.get("vmid") or 0))

    def _not_ours(self, entry: Mapping[str, Any], member: ownership.Member, why: str) -> dict[str, str]:
        """The line of a member the rule refuses: one with no record in a fixed sentence and the line that deletes it,
        any other in the rule's own words."""
        name = _plain(entry.get("name") or f"VMID {member.vmid}")
        if member.recorded or member.unread or member.template:
            return _item("problem", name, _plain(why, 400))
        text = (
            f"it is a member of pool {self.pool} with no record of this engine's in its notes, so it is not this"
            " fleet's: it is never changed"
        )
        if not entry.get("name"):
            return _item("todo", name, text)
        # The printer's whole line, never a sentence's, which would mask the run's --set as a person's free text.
        deletes = printer.line(
            "destroy",
            {"names": [entry["name"]], "confirm": entry["name"], "set": ["destroy_allow_unrecorded=true"]},
            refused=False,
            host_flag=self.host_flag,
        )
        return _item("todo", name, f"{text}; the line beside this deletes it all the same", deletes)

    def ready(self, item: Mapping[str, Any]) -> Future[dict[str, Any]] | None:
        """A VM's configuration this reader read already, as a finished future in the engine's shape."""
        if item.get("kind") != "config" or item.get("vmid") not in self.configs:
            return None
        done: Future[dict[str, Any]] = Future()
        done.set_result({**self.configs[item["vmid"]], "item": item})
        return done

    def later(self, run: Any, requested: Sequence[Mapping[str, Any]]) -> list[dict[str, object]]:
        """Under proxmox_audit_scope: node, where a section counts them, each VM outside the pool's configuration, its
        disks' storages and sizes being all that is kept of it (contents)."""
        if self.scope != "node" or not COUNTING & set(run.sections):
            return []
        return [
            {
                "kind": "outside",
                "vmid": one.get("vmid"),
                "node": one.get("node"),
                "path": f"nodes/{one.get('node')}/qemu/{one.get('vmid')}/config",
            }
            for one in self.listing
            if one.get("type", "qemu") == "qemu"
            and not one.get("template")
            and one.get("vmid") not in self.members_of
            and one.get("status", "unknown") != "unknown"
        ]

    def contents(
        self, run: Any, contents: list[dict[str, Any]], results: Sequence[Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        """Each storage's disks, with each VM outside the pool's that the storage did not list, made from its
        configuration: a volume of that storage, its VMID and its size, and nothing else."""
        outside: dict[tuple[str, str], list[dict[str, object]]] = {}
        for result in results:
            item = result.get("item") if isinstance(result, Mapping) else None
            if not isinstance(item, Mapping) or item.get("kind") != "outside" or result.get("status") != 200:
                continue
            config = _data(result)
            for storage, size in disks(config if isinstance(config, Mapping) else {}):
                outside.setdefault((str(item["node"]), storage), []).append(
                    {"volid": f"{storage}:", "vmid": item["vmid"], "size": size, "content": "images"}
                )
        if not outside:
            return contents
        made = []
        for one in contents:
            where = (str(one["item"].get("node")), str(one["item"].get("storage")))
            listed = _data(one)
            listed = list(listed) if isinstance(listed, list) else []
            seen = {volume.get("vmid") for volume in listed if isinstance(volume, Mapping)}
            more = [volume for volume in outside.get(where, []) if volume["vmid"] not in seen]
            if more and one.get("status") == 200:
                self.counted_outside = True
                one = {**one, "json": {"data": listed + more}}
            made.append(one)
        return made

    # --- what a VM is -----------------------------------------------------------------------------------------------
    def _fields(self, entry: Mapping[str, Any]) -> Mapping[str, Any]:
        number = entry.get("vmid")
        found = self.read.get(number) if isinstance(number, int) else None
        return found.fields if found else {}

    def joined(self, run: Any, entry: Mapping[str, Any]) -> bool:
        """Whether the VM joined the tailnet before: its record's joined names tailscale."""
        return "tailscale" in tuple(self._fields(entry).get("joined") or ())

    def settled(self, run: Any, given: Mapping[str, Any], entry: Mapping[str, Any]) -> Mapping[str, Any]:
        """given, the VM's settings, as its record changes them: one that keeps vpn=none wants no Tailscale, and one
        that keeps Remote Control off none of it; one an agent made is given the controller's GitHub login, its App's,
        or the vault's github_token only by a person (not_given, found.py's github_found)."""
        fields = self._fields(entry)
        off = fields.get("switched_off") or ()
        if VPN in off:
            tailscale = {**given["tailscale"], "wanted": False}
            asked = {**given["asked"]}
            asked["tailscale"] = {**asked["tailscale"], "wanted": False}
            given = {**given, VPN: switches.OFF[VPN], "tailscale": tailscale, "asked": asked}
        if REMOTE_CONTROL in off:
            given = {**given, "claude": {**given["claude"], "remote_control_wanted": False}}
        gives = self.own or given["github"]["token_set"]
        if not gives or fields.get("made_by_agent") != block.YES:
            return given
        return {**given, "github": {**given["github"], "not_given": True}}

    def _keyed(self, name: str) -> bool:
        """Whether the record of the VM called name says its host key was filed, on any computer."""
        return any(one.entry.get("name") == name and one.fields.get("keyed") for one in self.read.values())

    def unkeyed(self, run: Any, name: str, how: Mapping[str, Any], key_alias: str) -> tuple[str, str]:
        """Why the VM's SSH sections are not read, and the way on, where this computer has filed no host key for it:
        status takes none, so it is not dialled; where the known-hosts file cannot be read, that, with no way on."""
        known = str(how.get("known_hosts") or self.known_hosts)
        try:
            filed = bool(key_alias) and bool(hostkeys.kept(known, key_alias))
        except hostkeys.Refused as refused:
            return f"{one_line(str(refused), None)}, so its SSH sections are not read", ""
        if filed:
            return "", ""
        if self.own:
            return UNFILED.format(name=_plain(name)), ""
        # The way on is the printer's whole line, since a sentence around it would be cut where a report's fields are.
        files = printer.line("deploy", {"names": [name], "only": "provision"}, refused=False, host_flag=self.host_flag)
        if self._keyed(name) and key_alias not in self.vault_keys:
            return (
                "its host key, filed before, is neither here nor in the fleet's vault, and no run takes one again",
                f"on the computer that made it, {files}; then copy the fleet's folder here in place of this one",
            )
        return (
            f"no host key of {_plain(name)} is filed here and status takes none, so its SSH sections are not read; the"
            " line beside this, the first run from here that reaches it, files it",
            files,
        )

    def wanted(self, run: Any, vm_settings: Mapping[str, Any], entry: Mapping[str, Any], config: Any) -> dict[str, Any]:
        """What the settings ask of the VM, its size its own where its record says it was made with one, and its
        cloud-init user the record's automation account or vm_user, the settings' only where it has no record; never
        its disk, which no repair resizes (engine/create.py)."""
        fields = self._fields(entry)
        sized = any(fields.get(part) for part in ("cores", "memory", "disk"))
        asked = {key: one for key, one in vm_settings["drift"].items() if key != "disk"}
        if fields and "ciuser" in asked:
            # §16.10
            asked["ciuser"] = fields.get("automation") or vm_settings.get("asked", {}).get("user", asked["ciuser"])
        return {**asked, "sized": sized}

    # --- the fleet and the report --------------------------------------------------------------------------------
    def fleet(self, run: Any, fleet: dict[str, Any], results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """The fleet as the model made it, each VM's row from its record: its first deploy, its own repositories, the
        automation account it was made with, push, what a run switched off for it, and its unapplied change;
        nothing outside the pool said as outside it, since it is the pool that is read; under proxmox_audit_scope: pool,
        the other VMs present and empty; each storage's figure said where it counts less; and the template as
        pve/template.py judges it."""
        if "vms" not in fleet:
            return fleet
        fleet = dict(fleet)
        rows = []
        for vm in fleet["vms"]:
            row = {**vm, "kind": KINDS[0]}
            fields = self._fields(row)
            if fields:
                row["unfinished"] = fields.get("stage") != "finished"
                repositories = fields.get("repositories")
                row["own_repos"] = list(repositories) if repositories is not None else None
                row["made_by_agent"] = fields.get("made_by_agent") == block.YES
                row["automation"] = str(fields.get("automation") or "")
                row["push"] = fields.get("push") == block.YES
            row["switched_off"] = list(fields.get("switched_off") or ())
            joins = VPN not in row["switched_off"]
            taken = f"{ownership.IDENTITY}{fields.get('uuid')}" in self.taken
            name, converged = str(row.get("name") or ""), str(fields.get("converged") or "")
            row["unapplied"] = self._unapplied(name, converged, joins, taken)
            rows.append(row)
        fleet["vms"] = rows
        fleet["pool_outside"], fleet["pool_read"] = list[dict[str, object]](), True
        counted = POOL_ALONE if self.scope == "pool" else FLOOR if self.counted_outside else ""
        if self.scope == "pool":
            fleet["others"] = dict(NOTHING)
        if counted:
            fleet["storages"] = [{**one, "counted": counted} for one in fleet.get("storages") or []]
        if results:
            fleet["template"] = self._template(run, dict(fleet.get("template") or {}), results)
        return fleet

    def _unapplied(self, name: str, converged: str, joins: bool = True, taken: bool = False) -> str:
        """Whether the VM named name has a change to apply: its record's digest against the settings' and code's now
        (guest/desired.py's), under vpn=none where its record keeps it off (joins false), said with the line that
        applies it; for one the controller took (taken), against its configure's there and the one before the take,
        which differ by no change to the VM; not known where the record's, or each of them, is not."""
        if not name or not converged or self.desired is None:
            return NOT_KNOWN
        wanted = set[str]()
        for words in (() if joins else (False,), *([(joins, True)] if taken else [])):
            try:
                wanted.add(self.desired(name, *words))
            except (ValueError, OSError):
                continue
        if not wanted:
            return NOT_KNOWN
        if converged in wanted:
            return UNAPPLIED[0]
        line = printer.line("deploy", {"names": [name], "only": "configure"}, refused=False, host_flag=self.host_flag)
        self.said.append(_item("todo", name, CHANGED_SINCE.format(name=_plain(name)), line))
        return UNAPPLIED[1]

    def _template(self, run: Any, shown: dict[str, Any], results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """The template's row, the guest at the base template's ID (status/model.py's base_template), its drift
        pve/template.py's judgement alone, as aw deploy's: what differs, or nothing where it is as its settings would
        build it or is refused, which its own line says, or a cut build's VM, as _cut says it. None at that ID is the
        row's missing, which deploy builds."""
        entry = next((one for one in self.listing if one.get("vmid") == self.base.template_id), None)
        if shown.get("missing") or self.custom or entry is None:
            return shown
        try:
            listed = answers.resource(entry)
        except (answers.ProxmoxError, KeyError, TypeError, ValueError):
            return shown
        compared = template.listed(self.base, listed, readable=True)
        if compared is None:
            read = next((one for one in results if one.get("item", {}).get("kind") == "template"), None)
            if read is None or read.get("status") != 200:
                return shown
            try:
                config = answers.config(_data(read), str(entry.get("node")), int(entry["vmid"]), run.fleet["nic"])
            except (answers.ProxmoxError, KeyError, TypeError, ValueError):
                return shown
            try:
                found: Any = block.parse(config.description)
            except block.Unreadable as unreadable:
                found = unreadable
            compared = template.judge(self.base, listed, config, found, self.want, readable=True)
        shown["drift"] = list(compared.differences)
        if compared.refused:
            self.said.append(_item("todo", "template", _plain(compared.said(), 400)))
        if compared.outcome == template.CUT:
            self.said.extend(self._cut(compared))
        return shown

    def _cut(self, compared: template.Compared) -> list[dict[str, str]]:
        """A cut build's VM, as engine/template.py's _ended and _seed_cut judge it: nothing while its run still runs;
        where that run, one of this computer's, has ended, the line that removes it and builds, or on the seed route
        that route's way on; else the judgement's sentence with qm destroy."""
        vmid = compared.template_id
        try:
            here = jobs.find(self.jobs, compared.job)
            state = jobs.state(here) if here is not None else None
        except (OSError, ValueError) as error:
            why = f"this computer's jobs could not be read ({_plain(str(error), 200).rstrip('.')})"
        else:
            if state in ("running", "cancelling"):
                return []
            why = "that run is no run of this computer's" if state is None else ""
        said = _plain(compared.said(), 400)
        if why:
            return [_item("todo", "template", f"{said} It is left, since {why}: remove it (qm destroy {vmid}).")]
        if self.seed:
            way = f"remove it (qm destroy {vmid}), or set proxmox_template_route to ssh"
            return [_item("todo", "template", f"{said} On the seed route it is not removed through the API: {way}.")]
        line = printer.line("deploy", {"only": "template"}, refused=False, host_flag=self.host_flag)
        return [_item("todo", "template", said, line)]

    def _jobs(self, vms: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
        """A line for each VM whose record names another computer's run (a run from <computer> since <time>, its job
        line's: pve/record.py's claim), or a job alone that this computer has no record of, which a run on another
        computer left; and for each whose job here ended without saying how (lost)."""
        here_id = computer.read(Path(self.jobs).parent)
        items = []
        for vm in vms:
            name = str(vm.get("name") or "")
            try:
                held = block.claim(self._fields(vm).get("job"))
            except ValueError:
                continue
            if held is None or not name:
                continue
            job = held.job
            logs = Line("logs", {"job": job})
            elsewhere = printer.said("{logs} on that computer says how it went", {"logs": logs})
            if held.computer and held.computer_id != here_id:
                text = f"{held.said()} is changing it (job {job}), or ended before it took its line away"
                items.append(_item("todo", name, text, elsewhere))
                continue
            try:
                here = jobs.find(self.jobs, job)
                state = jobs.state(here) if here is not None else None
            except (OSError, ValueError):
                continue
            if here is None and not held.computer:
                text = (
                    f"its record names job {job}, which a run on another computer left: that run may be changing it"
                    " now, or ended before it took its line away"
                )
                items.append(_item("todo", name, text, elsewhere))
            elif state == "lost":
                items.append(
                    _item(
                        "problem",
                        name,
                        f"job {job}, which was changing it, ended without saying how it went (lost)",
                        printer.said("{logs} shows what it did", {"logs": logs}),
                    )
                )
        return items

    def report(self, run: Any, report: dict[str, Any]) -> dict[str, Any]:
        """The finished report, with this reader's lines beside the model's, ranked as the model ranks them, and the
        document's run time where a control VM gives an age."""
        report = dict(report)
        tag = str(run.settings.get("tag") or "agent-warehouse")
        kept = []
        for item in report.get("attention") or []:
            text = str(item.get("text") or "")
            # The model's lines of a name no VM of the fleet has, or two have, say it of the pool, not of a tag.
            if text.startswith((f"no VM tagged {tag} ", f"more than one VM tagged {tag} ")):
                item = {**item, "text": text.replace(f"VM tagged {tag}", f"VM of pool {self.pool}", 1)}
            kept.append(item)
        more = list(self.said) + self._jobs(report.get("vms") or []) + self.machines_yml.said()
        if self.scope == "pool" and report.get("proxmox", {}).get("version"):
            more.append(
                _item(
                    "todo",
                    "proxmox",
                    f"the node's VMs outside pool {self.pool} were not read: the token reads its pool alone"
                    " (proxmox_audit_scope: pool), so the other VMs and the capacity they hold are not counted",
                )
            )
        report["attention"] = kept
        return finished(report, more)

    def reads_proxmox(self) -> bool:
        return True

    def listed(self, run: Any) -> list[dict[str, Any]]:
        return self.machines_yml.listed()

    def machines(self, run: Any, fleet: dict[str, Any]) -> dict[str, Any]:
        return self.machines_yml.rows(fleet)


def finished(report: dict[str, Any], more: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """report with more beside its own lines, ranked as the model ranks them, counted, its exit, and the document's run
    time where a control VM gives an age."""
    kept = list(report.get("attention") or [])
    report["attention"] = ranked(kept + [one for one in more if one not in kept], report.get("vms") or [])
    report["counts"] = {level: sum(1 for one in report["attention"] if one["level"] == level) for level in LEVELS}
    worst = next((level for level in LEVELS if report["counts"][level]), "")
    report["exit"] = EXIT_OF.get(worst, 0)
    report[KNOWN_AT] = report.get("now")
    return report


def ranked(items: Sequence[Mapping[str, Any]], vms: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """items once each and in the model's order: by level, worst first, then by the VM's place in the report."""
    seen: set[tuple[str, str, str]] = set()
    once = []
    for one in items:
        key = (one["level"], one["vm"], one["text"])
        if key not in seen:
            seen.add(key)
            once.append(one)
    order = {level: at for at, level in enumerate(LEVELS)}
    place = {vm.get("name"): at for at, vm in enumerate(vms)}
    return sorted(once, key=lambda one: (order[one["level"]], place.get(one["vm"], -1)))
