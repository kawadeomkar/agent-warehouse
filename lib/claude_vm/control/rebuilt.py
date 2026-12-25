"""The computer's half of a controller rebuilt from its export (card L24b, §16.11): the export read with this computer's
key to the saves, the old controller asked whether it still answers, never a second copy beside one that runs, and
the restore step's request framed for the control VM (handover.py's restore)."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.schema import printer

if TYPE_CHECKING:
    from claude_vm.control import restore
    from claude_vm.control.client import state, transport
    from claude_vm.fleet.paths import Home
    from claude_vm.fleet.record import FleetRecord
    from claude_vm.pve.access import Administrator
    from claude_vm.pve.answers import Resource

REBUILD: Final = "rebuild"
OTHERS: Final = (
    "word", "add_device", "update", "reboot", "approval", "join", "approve", "retire", "export", "replace",
)  # fmt: skip
ALONE: Final = (
    "error: control --rebuild takes the control VM's own options alone (--address, --gateway, --nameserver, --name,"
    " --no-tpm and --replan): nothing was made"
)
PASSPHRASE: Final = "The passphrase of the store the export was made from, the one that opens it:"
UNCONTROLLED: Final = (
    "error: {file} names no controller: control --rebuild makes again a controller the fleet was handed to, and"
    " control alone makes the first, so nothing was made"
)
HANDING: Final = (
    "error: {file} hands the fleet over to the controller {controller}: control run again ends that hand-over, and a"
    " controller is rebuilt only once it has the fleet, so nothing was made"
)
UNKEYED: Final = (
    "error: this computer holds no key to the controller's saves ({path}), which its exports are sealed to: nothing"
    " was made"
)
UNREAD: Final = "error: {file} is not read ({why}): nothing was made"
ADDED_UNREAD: Final = (
    "The hosts {hosts}, added since the old controller was handed the fleet, are left behind: this computer cannot"
    " read their files ({why}), which the rebuilt controller would reach them by, so nothing is made or named there and"
    " their pools' marks and tokens stay as they are."
)
ADDED_HERE: Final = (
    "error: the host {host}, added since the old controller was handed the fleet, holds the control VM, and this"
    " computer cannot read its files ({why}), which the rebuilt controller would reach it by: nothing was made"
)
ANSWERS: Final = (
    "error: the controller {controller} still answers at {address}: a controller is rebuilt once its control VM is"
    " lost or broken, never beside one that runs, so nothing was made"
)
UNASKED: Final = (
    "error: whether the controller {controller} still answers at {address} is not known ({why}): a controller is"
    " rebuilt once its control VM answers no more, so nothing was made"
)
UNREACHED: Final = re.compile(
    r"ssh: (connect to host \S+ port [0-9]+: (Connection refused|Connection timed out|Operation timed out|No route to"
    r" host|Network is unreachable|Host is down)|Could not resolve hostname \S+: .+)"
)
UNRECORDED: Final = (
    "error: {record} names no control VM of the controller's: control --rebuild runs at the computer that made it or"
    " rebuilt it last, which knows that VM, so nothing was made"
)
OLD_RUNS: Final = (
    "error: the old control VM (VMID {vmid}) runs on {node} of the host {host}: stop it, and keep it stopped, before"
    " its controller is rebuilt, never beside it, so nothing was made"
)
OLD_UNREAD: Final = "error: the old control VM (VMID {vmid}) is not read on the host {host} ({why}): nothing was made"
OLD_UNWRITTEN: Final = (
    "error: the old control VM (VMID {vmid}) on the host {host} was not set not to start at boot ({why}): it is as it"
    " was, and nothing was made; run control --rebuild again"
)
OLD_HOST: Final = (
    "Its old control VM (VMID {vmid}) is on the host {host}, which this rebuild does not reach, so it is not checked"
    " or changed: keep it down there yourself, deleting it or never starting it again."
)
OLD_KEPT: Final = (
    "Its old control VM (VMID {vmid}) on the host {host} is stopped: it is set not to start at boot, its one change,"
    " and stays protected; keep it stopped until you remove it."
)
OLD_GONE: Final = "Its old control VM (VMID {vmid}) is not on the host {host} any more: nothing of it is changed."
OLD_OTHER: Final = "VMID {vmid} on the host {host} holds a VM this record did not make: nothing of it is changed."
BREAKS: Final = " Its trail breaks at row {row} ({breaks} breaks in all), as it was exported."
REPINNED: Final = (
    "Its host key is pinned again in {count} of this computer's agents; on every other computer of the fleet, copy"
    " {known_hosts} over that computer's own, and its agents', before it reaches the controller again."
)
OTHER: Final = (
    "error: {record} rebuilds the controller from another export (its digest begins {kept}): control --rebuild names"
    " that export again, so nothing was made"
)
ASKED: Final = (
    "control rebuilds the controller {controller} from the export {file}, made {made}, its trail's row {seq}: every"
    " device, passkey and approver comes back as it was then, the page's sessions, enrolments, pending approvals and"
    " push subscriptions do not, GitHub's sign-in is asked again, and every device is answered for its review alone"
    " until this computer ends it.{broken}"
)
REVIEWED: Final = (
    "Review every device at the page's Devices, revoking each that is not yours and removing each passkey that is"
    " not, then end the review here with {reviewed}."
)
SIGNED_OUT: Final = "Sign in to GitHub again at the page: an export never carries that sign-in."
REBUILT: Final = (
    "The controller {controller} is rebuilt on the control VM {name} (VMID {vmid}) at {address}, its host key pinned"
    " in {folder}, from the export {file}. {installed} {restored} {joined} {named} {handed} {repinned} Review every"
    " device at the page's Devices, revoking each that is not yours and removing each passkey that is not, then end"
    " the review here with {reviewed}; then sign in to GitHub again at the page, since an export never"
    " carries that sign-in. {recorded}"
)


@dataclass(frozen=True)
class Old:
    """The old control VM a rebuild replaces: its VMID, the mark its notes carry and the host it is on; and the hosts
    the old controller was handed, as the record kept them (name to where, bootstrap.py's _hosts_kept; card L24d)."""

    vmid: int
    mark: str
    host: str
    hosts: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Words:
    """What standing and unbooted say where the old control VM runs, is not read or is not written, each filled with
    its vmid, node, host and why and with filled: the rebuild's, or a take-over's (card L25d)."""

    runs: str = OLD_RUNS
    unread: str = OLD_UNREAD
    unwritten: str = OLD_UNWRITTEN
    filled: Mapping[str, object] = field(default_factory=dict)

    def said(self, sentence: str, **values: object) -> str:
        return printer.said(sentence, {**self.filled, **values})


REBUILDS: Final = Words()


@dataclass(frozen=True)
class Standing:
    """A VM at the old control VM's VMID: its node, whether it starts at boot, its config's digest, and whether its
    notes carry the old VM's mark (stopped where they do)."""

    node: str
    onboot: bool
    digest: str
    marked: bool = True


class Refused(Exception):
    """Why the rebuild is not made, one sentence."""


def read(path: Path, controller: state.Controller) -> tuple[restore.Restored, str]:
    """The export at path, a control VM's, opened with this computer's key to controller's saves and checked
    (restore.opened), and that key's recipient; Refused, saying why, where there is no key, the file is not read or is
    no such export, or its fleet's folder holds no record of controller's (restore.fleet_of, card L78)."""
    from claude_vm.control import restore
    from claude_vm.control.client import saves
    from claude_vm.fleet import export
    from claude_vm.secret import Secret

    try:
        key = saves.identity(controller)
    except saves.Failed as failed:
        raise Refused(f"error: {failed}: nothing was made") from None
    if key is None:
        raise Refused(UNKEYED.format(path=controller.folder / saves.KEY))
    data = _source(path, export.MOST_SOURCE)
    try:
        found = restore.opened(data, [Secret(str(key))])
        restore.fleet_of(found.folder, controller.controller)
    except restore.Refused as refused:
        raise Refused(str(refused)) from None
    return found, saves.recipient_of(key)


def _source(path: Path, most: int) -> bytes:
    """path's bytes, most and one at most, read only where it is a plain file (fleet/importing.py's source)."""
    import stat

    try:
        handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as error:
        raise Refused(UNREAD.format(file=path, why=error.strerror or type(error).__name__)) from None
    with os.fdopen(handle, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Refused(UNREAD.format(file=path, why="it is no plain file"))
        try:
            return stream.read(most + 1)
        except OSError as error:
            raise Refused(UNREAD.format(file=path, why=error.strerror or type(error).__name__)) from None


def controller_of(where: Home, record: FleetRecord) -> state.Controller:
    """The controller record names, as this computer's client folder reaches it; Refused where record names none, hands
    the fleet over still to a controller it does not name (a list to the one it names, machines to prove, passes: card
    L99a), or the folder does not reach it."""
    from claude_vm.control.client import state
    from claude_vm.fleet import record as records
    from claude_vm.fleet.record import NONE

    if record.handing_over is not None and record.handing_over.controller != record.controller:
        raise Refused(HANDING.format(file=records.path(where), controller=record.handing_over.controller))
    if record.controller == NONE:
        raise Refused(UNCONTROLLED.format(file=records.path(where)))
    try:
        found = state.switch(where, record)
    except state.Unenrolled as unenrolled:
        raise Refused(str(unenrolled)) from None
    if found is None:
        raise Refused(UNCONTROLLED.format(file=records.path(where)))
    return found


def answering(
    controller: state.Controller,
    control_dir: Path,
    connect: Callable[[state.Controller, Path], transport.Session] | None = None,
) -> bool:
    """Whether the controller answers a hello at all: greeted, refused at hello, or of another schema, all answers; a
    connection that never reached its ssh (UNREACHED), none; Refused, saying what was said, where the connection was
    lost otherwise, which tells neither."""
    from claude_vm.control.client import transport

    try:
        session = (connect or transport.connect)(controller, control_dir)
    except transport.Lost as lost:
        if lost.refusal:
            return True
        if UNREACHED.fullmatch(lost.why):
            return False
        named = {"controller": controller.controller, "address": controller.address}
        raise Refused(UNASKED.format(**named, why=lost.why)) from lost
    except transport.Skewed:
        return True
    session.end()
    return True


def added(home: Home, hosts: Sequence[str], environ: Mapping[str, str]) -> tuple[dict[str, bytes], dict[str, str]]:
    """The files of each of hosts at home as the hand-over's import takes them (export.host_carried, and the lines of
    HOP_KEYS that name it, export.hop_keys), by member name; and why for each host whose files cannot be read, its
    host.yml there among them (review 714's M1), none of whose files is given."""
    from claude_vm.fleet import export, overrides
    from claude_vm.fleet import hosts as layout

    carried: dict[str, bytes] = {}
    unread: dict[str, str] = {}
    for host in hosts:
        try:
            members = export.host_carried(home, host)
        except export.Refused as refused:
            unread[host] = str(refused).removeprefix("error: ").removesuffix(": no export is written")
            continue
        if f"{overrides.HOSTS}/{host}/{layout.HOST_FILE}" not in members:
            unread[host] = f"its {layout.HOST_FILE} is not there"
            continue
        carried |= members
    kept = {host.encode() for host in hosts if host not in unread}
    try:
        hops = export.hop_keys(home, environ)[0] if kept else b""
    except export.Refused:
        hops = b""
    lines = b"".join(each for each in hops.splitlines(keepends=True) if each.split(b" ", 1)[0] in kept)
    return carried | ({export.HOP_KEYS: lines} if lines else {}), unread


def folded(folder: Mapping[str, bytes], given: Mapping[str, bytes]) -> dict[str, bytes]:
    """folder, the export's fleet's folder, with given (added's) over it: each host given its files alone, and the
    lines of HOP_KEYS naming a host given replaced by given's."""
    from claude_vm.fleet import export, overrides

    def host_of(name: str) -> str | None:
        parts = name.split("/")
        return parts[1] if len(parts) == 3 and parts[0] == overrides.HOSTS else None

    hosts = {host_of(name) for name in given} - {None}
    kept = {name: data for name, data in folder.items() if host_of(name) not in hosts}
    old = kept.pop(export.HOP_KEYS, b"").splitlines(keepends=True)
    hops = b"".join(each for each in old if each.split(b" ", 1)[0].decode(errors="replace") not in hosts)
    hops += given.get(export.HOP_KEYS, b"")
    kept |= {name: data for name, data in given.items() if name != export.HOP_KEYS}
    return kept | ({export.HOP_KEYS: hops} if hops else {})


def listed(folder: Mapping[str, bytes]) -> str:
    """The SHA-256 of the machines.yml folder holds, in hex; "" where it holds none (export.folder_listed)."""
    from claude_vm.fleet import export

    return export.folder_listed(folder)


def framed(
    request: Mapping[str, Any], found: restore.Restored, given: Mapping[str, bytes] | None = None
) -> tuple[dict[str, Any], bytes]:
    """The restore step's request (handover.py's restore): request with the export's digest and trail head, each VM's
    public host key it carries by identity (card L90), and the sizes of the document, the packed store and the fleet's
    folder's archive (card L78), with given (added's) folded over it, that follow its line; and those bytes."""
    from claude_vm.fleet import export

    whole = folded(found.folder, given or {})
    folder = export.archive(dict(sorted(whole.items())), 0.0) if whole else b""
    sized = {**request, "digest": found.digest, "seq": found.seq, "hash": found.hashed, "hosts": dict(found.hosts)}
    sized |= {"document": len(found.document), "store": len(found.packed), "fleet": len(folder)}
    return sized, found.document + found.packed + folder


def line(request: Mapping[str, Any], tail: bytes) -> bytes:
    """The step's standard input: its request's JSON line, then tail, where it has one."""
    given = json.dumps(dict(request)).encode()
    return given + b"\n" + tail if tail else given


def asked(controller: str, file: object, found: restore.Restored) -> str:
    """What the question says of the rebuild of controller from the export file, found, where its trail breaks too."""
    made = "at a time it does not say" if found.made is None else found.made
    broken = "" if found.broken is None else BREAKS.format(row=found.broken, breaks=found.breaks)
    return ASKED.format(controller=controller, file=file, made=made, seq=found.seq, broken=broken)


def standing(admins: Mapping[str, Administrator], old: Old, words: Words = REBUILDS) -> Standing | None:
    """The VM at the old control VM's VMID as its own host has it, read by that host's administrator of admins (by host
    name): None where there is none or admins hold no such host, unmarked where its notes lack the mark; Refused, in
    words, where it does not stand stopped, or is not read (card L24d)."""
    from claude_vm.pve import outside
    from claude_vm.pve.answers import ProxmoxError, _flag
    from claude_vm.vendors.transport import TransportError

    admin = admins.get(old.host)
    if admin is None:
        return None
    try:
        listed = _vms(admin, old.vmid)
        if not listed:
            return None
        config = admin.config(listed[0].node, old.vmid)
        if not outside.marked(config.description, old.mark):
            return Standing(listed[0].node, _flag(config.values.get("onboot")), config.digest, marked=False)
        current = admin.current(listed[0].node, old.vmid)
    except (ProxmoxError, TransportError) as error:
        raise Refused(words.said(words.unread, vmid=old.vmid, host=old.host, why=error)) from None
    if current.status != "stopped":
        raise Refused(words.said(words.runs, vmid=old.vmid, node=listed[0].node, host=old.host))
    return Standing(listed[0].node, _flag(config.values.get("onboot")), config.digest)


def _vms(admin: Administrator, vmid: int) -> list[Resource]:
    """The host's qemu VMs at vmid: a function of its own, its loop out of standing's try (§16.8)."""
    return [entry for entry in admin.resources("vm") if entry.vmid == vmid and entry.type == "qemu"]


def unbooted(admins: Mapping[str, Administrator], old: Old, found: Standing | None, words: Words = REBUILDS) -> bool:
    """The old control VM found stopped still by its own host's administrator of admins, then set not to start at boot
    (onboot 0), its one change, where it starts at boot: whether that was written; nothing where found is None or
    unmarked; Refused, in words, where it runs now or cannot be read or written."""
    from claude_vm.pve import outside
    from claude_vm.pve.answers import ProxmoxError
    from claude_vm.vendors.transport import TransportError

    if found is None or not found.marked:
        return False
    admin = admins[old.host]
    try:
        current = admin.current(found.node, old.vmid)
    except (ProxmoxError, TransportError) as error:
        raise Refused(words.said(words.unread, vmid=old.vmid, host=old.host, why=error)) from None
    if current.status != "stopped":
        raise Refused(words.said(words.runs, vmid=old.vmid, node=found.node, host=old.host))
    if not found.onboot:
        return False
    try:
        outside.configure(admin, found.node, old.vmid, {"onboot": "0"}, found.digest)
    except (ProxmoxError, TransportError) as error:
        raise Refused(words.said(words.unwritten, vmid=old.vmid, host=old.host, why=error)) from None
    return True


def old_said(old: Old, found: Standing | None, hosts: Collection[str]) -> str:
    """What the question says of the old control VM, hosts those of the fleet's the rebuild reaches."""
    if old.host not in hosts:
        return OLD_HOST.format(vmid=old.vmid, host=old.host)
    said = OLD_GONE if found is None else OLD_KEPT if found.marked else OLD_OTHER
    return said.format(vmid=old.vmid, host=old.host)


def repinned(folder: Path) -> Sequence[str]:
    """Each agent's folder under folder given folder's known_hosts again, the controller's new host key with it: the
    agents so pinned (§16.11)."""
    import stat

    from claude_vm import store as atomic
    from claude_vm.control.client import state

    agents = folder / state.AGENTS
    try:
        listed = sorted(os.listdir(agents))
    except FileNotFoundError:
        return ()
    pinned = (folder / state.KNOWN_HOSTS).read_text(encoding="ascii")
    done = []
    for name in listed:
        target = agents / name / state.KNOWN_HOSTS
        if stat.S_ISDIR(os.lstat(agents / name).st_mode) and os.path.lexists(target):
            atomic.replace(target, pinned, 0o600)
            done.append(name)
    return tuple(done)


def repinned_said(agents: Sequence[str], folder: Path) -> str:
    """What the run says of the controller's host key pinned again."""
    from claude_vm.control.client import state

    return REPINNED.format(count=len(agents), known_hosts=folder / state.KNOWN_HOSTS)


def shown(path: object) -> Path:
    """The --rebuild value as a path, its ~ expanded."""
    return Path(os.path.expanduser(str(path)))
