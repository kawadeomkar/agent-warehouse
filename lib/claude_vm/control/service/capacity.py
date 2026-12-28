"""Each host's room, from the status read jobs' newest documents (status --json's capacity rows, status/model.py's
status_capacity): the nodes read, their sums and the largest node's CPU threads and memory; and whether a VM's size
could ever fit the node a new VM is made on, held to what that node has in all, never to what is free now. Beside it,
each host's storage rows, template and count of the VMs not the fleet's, as those documents hold them. The service
reads the documents the read job wrote, and nothing else (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, cast

from claude_vm.text import one_line

CAPACITY: Final = "capacity"
TOO_LARGE: Final = "deploy.too_large"
MIB: Final = 1 << 20
SIZED: Final = ("vm_cores", "vm_memory_mb", "proxmox_node")


@dataclass(frozen=True)
class Node:
    """A node its read read whole: its CPU threads, the share of them busy, its memory and the memory in use, in
    bytes."""

    node: str
    threads: int
    cpu: float
    memory: float
    memory_used: float


@dataclass(frozen=True)
class Room:
    """A host's nodes read, by its newest document, read at read_at: none where none was (read false)."""

    host: str
    read_at: float | None = None
    nodes: tuple[Node, ...] = ()

    @property
    def read(self) -> bool:
        return bool(self.nodes)

    @property
    def threads(self) -> int:
        return sum(node.threads for node in self.nodes)

    @property
    def busy(self) -> float:
        return sum(node.cpu * node.threads for node in self.nodes)

    @property
    def memory(self) -> float:
        return sum(node.memory for node in self.nodes)

    @property
    def memory_used(self) -> float:
        return sum(node.memory_used for node in self.nodes)

    @property
    def largest_threads(self) -> int:
        return max((node.threads for node in self.nodes), default=0)

    @property
    def largest_memory(self) -> float:
        return max((node.memory for node in self.nodes), default=0)

    def fits(self, node: object, cores: int | None, memory_mb: int | None) -> bool | None:
        """Whether a VM of cores and memory_mb (None: that part not compared) could ever fit node, the one a new VM is
        made on (proxmox_node, the template's), as its job judges it: neither past the threads nor past the memory
        that node has in all; None where that node was not read."""
        found = self.node(node)
        if found is None:
            return None
        if cores is not None and cores > found.threads:
            return False
        return memory_mb is None or memory_mb * MIB <= found.memory

    def node(self, name: object) -> Node | None:
        """The node read of that name; None where none was."""
        return next((each for each in self.nodes if each.node == name), None)

    def said(self) -> dict[str, object]:
        """The room as an answer carries it: each node read, the sums and the largest node's figures."""
        nodes = [
            {
                "node": node.node,
                "threads": node.threads,
                "cpu": node.cpu,
                "memory": int(node.memory),
                "memory_used": int(node.memory_used),
            }
            for node in self.nodes
        ]
        largest = {"threads": self.largest_threads, "memory": int(self.largest_memory)}
        totals = {"threads": self.threads, "memory": int(self.memory), "memory_used": int(self.memory_used)}
        room = {"host": self.host, "read_at": self.read_at, "read": self.read, "nodes": nodes}
        return {**room, **totals, "largest": largest}


def rooms(answer: object) -> dict[str, Room]:
    """Each host of the status operation's answer (status_read.shown's) by the host: its newest document's nodes read,
    a node not read or with a figure not a finite number left out."""
    hosts = answer.get("hosts") if isinstance(answer, Mapping) else None
    found: dict[str, Room] = {}
    for host, entry in hosts.items() if isinstance(hosts, Mapping) else ():
        if not isinstance(entry, Mapping):
            continue
        report = entry.get("report")
        listed = report.get(CAPACITY) if isinstance(report, Mapping) else None
        nodes = tuple(
            Node(
                str(node.get("node") or ""),
                int(_number(node.get("threads"))),
                _number(node.get("cpu")),
                _number(node.get("memory")),
                _number(node.get("memory_used")),
            )
            for node in (listed if isinstance(listed, list) else ())
            if isinstance(node, Mapping) and node.get("read") is True
        )
        at = entry.get("read_at")
        found[str(host)] = Room(str(host), _number(at) if _finite(at) else None, nodes)
    return found


@dataclass(frozen=True)
class Storage:
    """A storage row its read read whole: its name and node, the bytes in use and in all, the bytes of the fleet's own
    disks on it (None where the read did not say), and whether it is shared."""

    storage: str
    node: str
    used: float
    total: float
    ours: float | None
    shared: bool


@dataclass(frozen=True)
class Template:
    """The host's template as its read found it: its name, when it was made (None where not said), and whether the
    read found it missing, or it is the person's own (template_custom)."""

    name: str
    built: float | None
    missing: bool
    custom: bool


@dataclass(frozen=True)
class Stored:
    """A host's storage rows, its template and how many VMs on it are not the fleet's, by its newest document: none,
    None and None where the document did not say them."""

    host: str
    storages: tuple[Storage, ...] = ()
    template: Template | None = None
    others: int | None = None


def stored(answer: object) -> dict[str, Stored]:
    """Each host of the status operation's answer by the host, as rooms reads it: its newest document's storage rows in
    the report's order (a row with a figure not a finite number left out), its template and its others' count, every
    string one line of at most screens.FIELD_MOST characters."""
    from claude_vm.control.service.page.screens import FIELD_MOST

    hosts = answer.get("hosts") if isinstance(answer, Mapping) else None
    found: dict[str, Stored] = {}
    for host, entry in hosts.items() if isinstance(hosts, Mapping) else ():
        if not isinstance(entry, Mapping):
            continue
        said = entry.get("report")
        report: Mapping[str, object] = said if isinstance(said, Mapping) else {}
        listed = report.get("storages")
        rows = (_storage(row, FIELD_MOST) for row in (listed if isinstance(listed, list) else ()))
        others = report.get("others")
        count = others.get("count") if isinstance(others, Mapping) else None
        whole = count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None
        template = _template(report.get("template"), FIELD_MOST)
        found[str(host)] = Stored(str(host), tuple(row for row in rows if row is not None), template, whole)
    return found


def _storage(row: object, most: int) -> Storage | None:
    if not isinstance(row, Mapping):
        return None
    used, total, ours = row.get("used"), row.get("total"), row.get("ours")
    if not (_finite(used) and _finite(total)) or (ours is not None and not _finite(ours)):
        return None
    kept = None if ours is None else _number(ours)
    name, node = _line(row.get("storage"), most), _line(row.get("node"), most)
    return Storage(name, node, _number(used), _number(total), kept, row.get("shared") is True)


def _template(value: object, most: int) -> Template | None:
    if not isinstance(value, Mapping) or not value:
        return None
    built = value.get("built")
    made = _number(built) if _finite(built) else None
    return Template(_line(value.get("name"), most), made, value.get("missing") is True, value.get("custom") is True)


def _line(value: object, most: int) -> str:
    return one_line(value, most) if isinstance(value, str) else ""


def sized(layer: Mapping[str, object], host: str) -> dict[str, object]:
    """vm_cores, vm_memory_mb and proxmox_node for host as the fleet's layer (control/layer.py's of) gives them to its
    jobs, its defaults among them; one that cannot be read is left out."""
    from claude_vm.control import layer as layered

    try:
        values = layered.resolved(layer, host)
    except (layered.Unread, KeyError):
        return {}
    found: dict[str, object] = {}
    for name in SIZED:
        value = values[name].value if name in values else None
        if type(value) in (int, str):
            found[name] = value
    return found


def _finite(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _number(value: object) -> float:
    return float(cast("float", value)) if _finite(value) else 0.0
