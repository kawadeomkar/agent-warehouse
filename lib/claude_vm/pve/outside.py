"""The administrator's calls of control (card L18; §16.5): on the control VM, outside the fleet's pool, a clone into no
pool with notes of its own, its configuration, disk, start, stop and deletion (L54), one file read by its guest agent;
the status reads' read-only token (L18c), and the retire's tokens (L63); the pool's mark named at the last step
(L18j); a fleet VM's cloud-init keys set to the fleet's key (L19). Each is sent once, by the client's own sending, and
decides nothing; privileges.CONTROL_CALLS holds the rows."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Final

from . import answers
from .access import Administrator, FoundEntry
from .answers import Malformed, Task
from .client import (
    DISK,
    NO_AGENT,
    REFUSED_STATUS,
    SIZE,
    VM_NAME,
    Changed,
    NoAgent,
    NotRunning,
    Refused,
    _node,
    _stopped,
    _vmid,
)

if TYPE_CHECKING:
    from ..secret import Secret
    from .answers import VmConfig
    from .ownership import Owned

QEMU: Final = "nodes/{node}/qemu/{vmid}"
FILE_MOST: Final = 16384
NOTES: Final = (
    "agent-warehouse's control VM, made by its bootstrap outside the fleet's pool: never one of its machines."
)
MARK: Final = "mark="
AUDIT: Final = "audit"
AUDITOR: Final = "PVEAuditor"
AUDIT_NOTE: Final = "agent-warehouse: the control VM's status reads, read-only (control)"


def notes(mark: str) -> str:
    """The control VM's notes, NOTES and the mark that ties it to the record it was cloned by."""
    return f"{NOTES} {MARK}{mark}"


def marked(description: str, mark: str) -> bool:
    """Whether a VM's notes hold mark as notes() writes it."""
    return f"{MARK}{mark}" in description.split()


def clone(admin: Administrator, node: str, source: int, newid: int, name: str, mark: str) -> Task:
    """POST a full clone of the template source on node onto newid, named name, its notes notes(mark), in no pool:
    the Task. Exists where newid is taken, at the call or in its task (follow)."""
    node, source, newid = _node(node), _vmid(source), _vmid(newid)
    if not isinstance(name, str) or not VM_NAME.fullmatch(name):
        raise ValueError("a VM's name is one Proxmox takes: letters, digits, dots and dashes")
    if not isinstance(mark, str) or not mark.isalnum():
        raise ValueError("a clone's mark is letters and digits")
    form = {"newid": newid, "name": name, "full": 1, "description": notes(mark)}
    upid = admin._send("POST", f"{QEMU.format(node=node, vmid=source)}/clone", source, form=form, newid=newid)
    return answers.task(upid, node, "clone", newid, source)


def configure(admin: Administrator, node: str, vmid: int, changes: Mapping[str, str], digest: str) -> None:
    """PUT changes into the VM's configuration, sent with the digest it was read at."""
    node, vmid = _node(node), _vmid(vmid)
    if not changes or not all(isinstance(value, str) for value in changes.values()):
        raise ValueError("a configuration's write sends one value or more, each a str")
    admin._send("PUT", f"{QEMU.format(node=node, vmid=vmid)}/config", vmid, form={**changes, "digest": digest})


def resize(admin: Administrator, node: str, vmid: int, disk: str, size: str, digest: str) -> Task:
    """PUT the VM's disk grown to size (16G), sent with the digest its configuration was read at: the Task."""
    node, vmid = _node(node), _vmid(vmid)
    if not (isinstance(disk, str) and DISK.fullmatch(disk) and isinstance(size, str) and SIZE.fullmatch(size)):
        raise ValueError("a resize names a disk (scsi0, virtio0, sata0, ide0, ...) and a size (16G)")
    form = {"disk": disk, "size": size, "digest": digest}
    upid = admin._send("PUT", f"{QEMU.format(node=node, vmid=vmid)}/resize", vmid, form=form)
    return answers.task(upid, node, "resize", vmid)


def start(admin: Administrator, node: str, vmid: int) -> Task:
    """POST the VM's start: the Task."""
    node, vmid = _node(node), _vmid(vmid)
    upid = admin._send("POST", f"{QEMU.format(node=node, vmid=vmid)}/status/start", vmid)
    return answers.task(upid, node, "start", vmid)


def stop(admin: Administrator, node: str, vmid: int, digest: str) -> Task:
    """POST the control VM stopped at once: the Task. Its configuration is read again first: Changed, nothing sent,
    where it is not the one read at digest (another VM at its VMID, or a change made since)."""
    node, vmid = _node(node), _vmid(vmid)
    if admin.config(node, vmid).digest != digest:
        raise Changed(vmid, "changed since the read that found it the record's control VM")
    upid = admin._send("POST", f"{QEMU.format(node=node, vmid=vmid)}/status/stop", vmid)
    return answers.task(upid, node, "stop", vmid)


def delete(admin: Administrator, node: str, vmid: int, digest: str) -> Task:
    """DELETE the control VM with its disks, those its configuration no longer lists but that carry its VMID too: the
    Task. Proxmox's deletion takes no digest, so its configuration is read again first: Changed, nothing sent, where it
    is not the one read at digest."""
    node, vmid = _node(node), _vmid(vmid)
    if admin.config(node, vmid).digest != digest:
        raise Changed(vmid, "changed since the read that found it the record's control VM: a deletion takes no digest")
    query = {"destroy-unreferenced-disks": "1"}
    upid = admin._send("DELETE", QEMU.format(node=node, vmid=vmid), vmid, query=query)
    return answers.task(upid, node, "delete", vmid)


def read_file(admin: Administrator, node: str, vmid: int, path: str, deadline: float | None = None) -> str:
    """GET one file of the guest's through its agent, on the agent's transport, by its absolute path, within deadline
    seconds where given: its text, at most FILE_MOST characters. NotRunning for a VM that is not running, NoAgent for
    one with no agent configured, Refused while the agent does not answer or the file is not there, Malformed where
    the answer holds no such text or the agent cut it."""
    node, vmid = _node(node), _vmid(vmid)
    if not isinstance(path, str) or not path.startswith("/") or any(ord(ch) < 32 for ch in path):
        raise ValueError("a guest's file is read by its absolute path")
    asked = f"{QEMU.format(node=node, vmid=vmid)}/agent/file-read"
    try:
        said = admin._get(asked, {"file": path}, deadline=deadline, agent=True)
    except Refused as refused:
        if refused.status == REFUSED_STATUS and NO_AGENT.fullmatch(refused.reason.strip()):
            raise NoAgent(vmid) from None
        if refused.status == REFUSED_STATUS and _stopped(refused.reason, vmid):
            raise NotRunning(vmid) from None
        raise
    content = said.get("content") if isinstance(said, dict) else None
    if not isinstance(content, str) or len(content) > FILE_MOST or (isinstance(said, dict) and said.get("truncated")):
        raise Malformed(f"Proxmox answered GET {asked} with no whole file")
    return content


class Taken(Exception):
    """The token the fleet runs on is named AUDIT: never deleted."""


def audit_token(admin: Administrator, user: str, fleet: str) -> Secret:
    """user's token AUDIT made with privilege separation, where user holds it deleted first, its grants too (unaudited),
    so that no secret a run stopped before keeping is left good and no setting or grant of another's is kept; granted
    AUDITOR on /, which separation narrows to user's own: the secret. Taken, before any call, where fleet, the name of
    the token the fleet runs on, is AUDIT."""
    if fleet == AUDIT:
        raise Taken(f"{user}!{AUDIT} is the token the fleet runs on")
    unaudited(admin, user, fleet)
    token = admin.token_make(user, AUDIT, AUDIT_NOTE, True)
    admin.acl_set("/", AUDITOR, token.id)
    return token.secret


def token_again(admin: Administrator, user: str, name: str) -> Secret:
    """user's token name, the one the fleet runs on, made again (regenerate), its settings and grants kept: its new
    secret, every earlier copy refused from now on (§16.11's retire, step 9). Taken, before any call, where name is
    AUDIT."""
    if name == AUDIT:
        raise Taken(f"{user}!{AUDIT} is the status reads' token, never the fleet's")
    return admin.token_regenerate(user, name).secret


def unaudited(admin: Administrator, user: str, fleet: str) -> bool:
    """user's token AUDIT deleted where user holds it, each grant naming it taken away first, which Proxmox's token
    delete leaves in user.cfg (§16.11's retire, step 9; card L43's finding 34): whether it was there. Taken, before any
    call, where fleet, the name of the token the fleet runs on, is AUDIT."""
    if fleet == AUDIT:
        raise Taken(f"{user}!{AUDIT} is the token the fleet runs on")
    held = {token.id for each in admin.users() if each.userid == user for token in each.tokens}
    if f"{user}!{AUDIT}" not in held:
        return False
    token_deleted(admin, user, AUDIT)
    return True


def token_deleted(
    admin: Administrator,
    user: str,
    name: str,
    *,
    sending: Callable[[FoundEntry | None], None] | None = None,
    sent: Callable[[FoundEntry | None], None] | None = None,
) -> tuple[FoundEntry, ...]:
    """user's token name deleted, each grant naming it taken away first, which Proxmox's token delete leaves in
    user.cfg (card L43's finding 34): control's audit token (unaudited) and init's own (engine/init_api.py). sending and
    sent are told of each grant's call (None for the token's) before it goes and once it is taken. The grants taken."""
    subject = f"{user}!{name}"
    taken = tuple(entry for entry in admin.acl() if entry.kind == "token" and entry.subject == subject)
    for entry in (*taken, None):
        if sending is not None:
            sending(entry)
        if entry is None:
            admin.token_delete(user, name)
        else:
            admin.acl_delete(entry.path, entry.role, entry.subject)
        if sent is not None:
            sent(entry)
    return taken


def pool_marked(admin: Administrator, pool: str, named: Callable[[str], str], write: bool = True) -> bool:
    """pool's comment read and named's of it, which refuses as it says, sent in its place where write and it differs:
    whether it differs (§16.11's last step, fleet/mark.py's named)."""
    comment = admin.pool(pool).comment
    after = named(comment)
    if write and after != comment:
        admin.pool_comment(pool, after)
    return after != comment


def machine_keys(admin: Administrator, vm: Owned, line: str) -> bool:
    """vm's cloud-init keys in Proxmox (sshkeys) set to line alone, one key's line with its comment, a fleet VM's (an
    Owned): its configuration read and held to its SMBIOS UUID, then written with that read's digest (edit_config),
    nothing sent where they are that line already. Whether they were written."""
    import urllib.parse

    if not isinstance(line, str) or len(line.split()) != 3 or " ".join(line.split()) != line:
        raise ValueError("a VM's cloud-init key is one public key's line: its type, base64 and comment")

    def edit(config: VmConfig) -> dict[str, str] | None:
        held = urllib.parse.unquote(str(config.values.get("sshkeys") or ""))
        return None if [each.strip() for each in held.splitlines() if each.strip()] == [line] else {"sshkeys": line}

    return bool(admin.edit_config(vm, edit))
