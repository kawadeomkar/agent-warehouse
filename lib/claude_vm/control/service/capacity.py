"""Each host's room, from the status read jobs' newest documents (status --json's capacity rows, status/model.py's
status_capacity): the nodes read, their sums and the largest node's CPU threads and memory; and whether a VM's size
could ever fit the node a new VM is made on, held to what that node has in all, never to what is free now. The service
reads the documents the read job wrote, and nothing else (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, cast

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
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _number(value: object) -> float:
    return float(cast("float", value)) if _finite(value) else 0.0
