"""The administrator's calls on the control VM, which the fleet's pool never holds (card L18; §16.5): a clone
into no pool, its configuration written with its digest, its start, and its guest agent's ping and one file read.
Each is sent once, through the administrator's client, and decides nothing; privileges.CONTROL_CALLS holds the rows."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from . import answers
from .access import Administrator
from .answers import Malformed, Task
from .client import VM_NAME, Denied, Refused, _node, _vmid

QEMU: Final = "nodes/{node}/qemu/{vmid}"
FILE_MOST: Final = 16384


def _sent(
    admin: Administrator,
    method: str,
    path: str,
    *,
    query: Mapping[str, Any] | None = None,
    form: Mapping[str, Any] | None = None,
) -> Any:
    admin.version()
    asked = f"{method} {path}"
    answer = admin._request(method, path, query=query, form=form)
    if answer.status in (401, 403):
        raise Denied(answer.status, asked)
    if answer.status != 200:
        raise Refused(answer.status, admin._words(answer.reason, 200), asked)
    return answers.data(answer.body, asked)


def clone(admin: Administrator, node: str, source: int, newid: int, name: str) -> Task:
    """POST a full clone of the template source on node onto newid, named name, in no pool: the Task."""
    node, source, newid = _node(node), _vmid(source), _vmid(newid)
    if not isinstance(name, str) or not VM_NAME.fullmatch(name):
        raise ValueError("a VM's name is one Proxmox takes: letters, digits, dots and dashes")
    form = {"newid": newid, "name": name, "full": 1}
    upid = _sent(admin, "POST", f"{QEMU.format(node=node, vmid=source)}/clone", form=form)
    return answers.task(upid, node, "clone", newid, source)


def configure(admin: Administrator, node: str, vmid: int, changes: Mapping[str, str], digest: str) -> None:
    """PUT changes into the VM's configuration, sent with the digest it was read at."""
    node, vmid = _node(node), _vmid(vmid)
    if not changes or not all(isinstance(value, str) for value in changes.values()):
        raise ValueError("a configuration's write sends one value or more, each a str")
    _sent(admin, "PUT", f"{QEMU.format(node=node, vmid=vmid)}/config", form={**changes, "digest": digest})


def start(admin: Administrator, node: str, vmid: int) -> Task:
    """POST the VM's start: the Task."""
    node, vmid = _node(node), _vmid(vmid)
    upid = _sent(admin, "POST", f"{QEMU.format(node=node, vmid=vmid)}/status/start")
    return answers.task(upid, node, "start", vmid)


def ping(admin: Administrator, node: str, vmid: int) -> bool:
    """POST the guest agent's ping: whether it answered; a refusal of Proxmox's (no agent yet) is False."""
    node, vmid = _node(node), _vmid(vmid)
    try:
        _sent(admin, "POST", f"{QEMU.format(node=node, vmid=vmid)}/agent/ping")
    except Refused:
        return False
    return True


def read_file(admin: Administrator, node: str, vmid: int, path: str) -> str:
    """GET one file of the guest's through its agent, by its absolute path: its text, at most FILE_MOST characters;
    Malformed where the answer holds no such text or the agent cut it."""
    node, vmid = _node(node), _vmid(vmid)
    if not isinstance(path, str) or not path.startswith("/") or any(ord(ch) < 32 for ch in path):
        raise ValueError("a guest's file is read by its absolute path")
    asked = f"{QEMU.format(node=node, vmid=vmid)}/agent/file-read"
    said = _sent(admin, "GET", asked, query={"file": path})
    content = said.get("content") if isinstance(said, dict) else None
    if not isinstance(content, str) or len(content) > FILE_MOST or (isinstance(said, dict) and said.get("truncated")):
        raise Malformed(f"Proxmox answered GET {asked} with no whole file")
    return content
