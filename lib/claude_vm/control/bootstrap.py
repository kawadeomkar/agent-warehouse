"""control's bootstrap at a computer, its first part (card L18; docs/architecture/engine/11-control.md §16.11): the plan
and the yes, then, as the administrator, the control VM cloned outside the fleet's pool, configured, started, and its
host key read through its guest agent and pinned in the client's state folder. Each step reads what is there before it
acts, so a run that stopped is run again; the administrator's credential is held in memory alone and never sent to the
control VM."""

from __future__ import annotations

import ipaddress
import json
import os
import time
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from ..schema import printer
from ..schema.printer import line
from ..schema.words import EXITS, Line
from ..text import one_line
from . import names
from .client import state

if TYPE_CHECKING:
    from ..pve.access import Administrator
    from ..runs.attached import Context

NAME: Final = names.CONTROL_VM
RECORD: Final = "bootstrap.json"
KEY: Final = "bootstrap_key"
FORMAT: Final = 1
HOST_KEY: Final = "/etc/ssh/ssh_host_ed25519_key.pub"
TPM: Final = "tpmstate0"
DISKS: Final = ("scsi0", "virtio0", "sata0", "ide0")
PING_EVERY: Final = 2.0
PING_MOST: Final = 300.0
PROGRAM_ROOT: Final = Path(__file__).resolve().parents[3]
NO_TERMINAL: Final = (
    "error: control asks an administrator's credential at a terminal, and standard input is none: nothing was made"
)
UNBUILT: Final = "error: control --retire is not built yet (card L25): nothing was asked"
UNSAID: Final = "error: control makes the control VM at its static address: give {flags}; nothing was made"
LEFT: Final = "Stopped before anything was made: the administrator's login or the yes was left."
HANDED: Final = (
    "The control VM {name} (VMID {vmid}) runs at {address}, its host key pinned in {folder}. Installing the controller"
    " and the hand-over are not built yet (card L18's split); once they are, it goes on from all of this: {line}"
)


class Refused(Exception):
    """The bootstrap stops, in one sentence; what it made before stays, and a run again goes on from it."""


@dataclass(frozen=True)
class Plan:
    """What control makes: on node, from the base template, the VM name outside pool, at address (an interface's, with
    its prefix) behind gateway, asking nameserver, with a TPM's state volume on storage where tpm."""

    node: str
    template: int
    pool: str
    storage: str
    name: str
    address: str
    gateway: str
    nameserver: str
    tpm: bool

    @property
    def ip(self) -> str:
        return str(ipaddress.ip_interface(self.address).ip)


def given(values: Mapping[str, object]) -> tuple[str, str, str, str, bool]:
    """control's address, gateway, name server, name and whether a TPM, held to their forms; Refused, naming what is
    missing or wrong, otherwise."""
    address, gateway = str(values.get("address") or ""), str(values.get("gateway") or "")
    missing = [f"--{field}" for field, value in (("address", address), ("gateway", gateway)) if not value]
    if missing:
        raise Refused(UNSAID.format(flags=" and ".join(missing)))
    try:
        interface = ipaddress.ip_interface(address)
        if "/" not in address or interface.network.prefixlen in (0, interface.max_prefixlen):
            raise ValueError
    except ValueError:
        raise Refused(f"error: --address {address} is no address with its prefix's length, as 192.0.2.20/24") from None
    nameserver = str(values.get("nameserver") or gateway)
    for flag, value in (("--gateway", gateway), ("--nameserver", nameserver)):
        try:
            if ipaddress.ip_address(value) not in interface.network and flag == "--gateway":
                raise Refused(f"error: --gateway {value} is outside {interface.network}: nothing was made")
        except ValueError:
            raise Refused(f"error: {flag} {value} is no IP address: nothing was made") from None
    return address, gateway, nameserver, str(values.get("name") or NAME), values.get("no_tpm") is not True


def lines(plan: Plan, vmid: int) -> list[str]:
    """The plan as the yes is asked of it."""
    tpm = (
        f"  a virtual TPM's state volume on {plan.storage}, which the store's machine slot is sealed to"
        if plan.tpm
        else "  no virtual TPM: the store opens by its passphrase alone, asked after every restart"
    )
    return [
        f"control makes the control VM {plan.name}, VMID {vmid}, on {plan.node}, as the administrator:",
        f"  a full clone of the base template {plan.template}, in no pool, never one of {plan.pool}'s machines",
        f"  its static address {plan.address}, its gateway {plan.gateway} and its name server {plan.nameserver}",
        "  its disk left out of every backup, started at boot, and protected from removal",
        tpm,
        f"  the account {names.BOOTSTRAP} with a key made here, which the hand-over removes",
        "  started, and its host key read through its guest agent and pinned here",
    ]


def bootstrap_key(folder: Path) -> str:
    """The bootstrap key's public line, the key made in folder where none is: an ed25519 key, its private half 0600."""
    private, public = folder / KEY, folder / f"{KEY}.pub"
    if not (private.is_file() and public.is_file()):
        private.unlink(missing_ok=True)
        public.unlink(missing_ok=True)
        _made(private, public)
    said = public.read_text(encoding="utf-8").strip()
    if len(said.split()) < 2 or "\n" in said:
        raise Refused(f"error: {public} holds no one public key: remove it and its private half, and run control again")
    return said


def _made(private: Path, public: Path) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    from .. import store as atomic

    key = ed25519.Ed25519PrivateKey.generate()
    kept = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
    )
    said = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    atomic.replace(private, kept.decode("ascii"), 0o600)
    atomic.replace(public, f"{said.decode('ascii')} {names.BOOTSTRAP}\n", 0o600)


def recorded(folder: Path) -> dict[str, Any] | None:
    """The bootstrap's record in folder: the VMID it took and the name and node it is for; None where there is none."""
    try:
        said = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        said = None
    if not (isinstance(said, dict) and said.get("format") == FORMAT and isinstance(said.get("vmid"), int)):
        raise Refused(f"error: {folder / RECORD} is no record of control's: remove it only once no VM is at its VMID")
    return said


def _record(folder: Path, plan: Plan, vmid: int) -> None:
    from .. import store as atomic

    said = {"format": FORMAT, "node": plan.node, "name": plan.name, "vmid": vmid}
    atomic.replace(folder / RECORD, json.dumps(said, indent=2) + "\n", 0o600)


def wanted(plan: Plan, config: Mapping[str, Any], public: str) -> dict[str, str]:
    """What the control VM's configuration lacks of the plan's: each key with the value to write, none where it holds
    the plan's already."""
    want = {
        "ipconfig0": f"ip={plan.address},gw={plan.gateway}",
        "nameserver": plan.nameserver,
        "ciuser": names.BOOTSTRAP,
        "onboot": "1",
        "protection": "1",
        "agent": "1",
    }
    changes = {key: value for key, value in want.items() if str(config.get(key, "")) != value}
    if urllib.parse.unquote(str(config.get("sshkeys", ""))).strip() != public:
        changes["sshkeys"] = urllib.parse.quote(public + "\n", safe="")
    disk = next((key for key in DISKS if key in config), None)
    if disk is None:
        raise Refused(f"error: the control VM {plan.name} has no disk of {', '.join(DISKS)}: nothing more was changed")
    options = str(config[disk]).split(",")
    if "backup=0" not in options:
        changes[disk] = ",".join([*(option for option in options if not option.startswith("backup=")), "backup=0"])
    if plan.tpm and TPM not in config:
        changes[TPM] = f"{plan.storage}:1,version=v2.0"
    return changes


def pinned(folder: Path, ip: str, said: str) -> str:
    """The host key said, an ed25519 key line, filed for ip in folder's known_hosts; Refused where it is no such line,
    or another key is filed there already."""
    from .. import store as atomic
    from ..guest import keys

    words = said.strip().split()
    key = keys.parsed(" ".join(words[:2])) if len(words) >= 2 and "\n" not in said.strip() else None
    if key is None or key.type != "ssh-ed25519":
        raise Refused(f"error: the control VM's agent read no ed25519 host key at {HOST_KEY}: nothing was pinned")
    entry = f"{ip} {key.type} {key.data}\n"
    filed = folder / state.KNOWN_HOSTS
    try:
        held = filed.read_text(encoding="utf-8")
    except FileNotFoundError:
        held = None
    if held is not None and held != entry:
        raise Refused(
            f"error: the control VM's host key, {key.fingerprint}, is not the one {filed} pins: nothing was changed."
            " Remove that file only where the control VM was made again"
        )
    if held is None:
        atomic.replace(filed, entry, 0o600)
    return key.fingerprint


@dataclass(frozen=True)
class Made:
    """The control VM made or found: its VMID, the host key's fingerprint, and what this run did, a word a step."""

    vmid: int
    fingerprint: str
    did: tuple[str, ...]


def made(
    admin: Administrator,
    plan: Plan,
    folder: Path,
    vmid: int,
    *,
    public: str,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    most: float = PING_MOST,
) -> Made:
    """The control VM at vmid as plan says, each step after a read of what is there: cloned where no VM is, its
    configuration's missing keys written, started where it is not running, its agent waited for, and its host key read
    and pinned. Refused where vmid holds another VM, one in a pool, or a template."""
    from ..pve import outside

    did: list[str] = []
    base = admin.config(plan.node, plan.template)
    if not base.template:
        raise Refused(f"error: VMID {plan.template} on {plan.node} is no template: control clones the base template")
    listed = {entry.vmid: entry for entry in admin.resources("vm") if entry.vmid is not None}
    entry = listed.get(vmid)
    if entry is None:
        admin.follow(outside.clone(admin, plan.node, plan.template, vmid, plan.name))
        did.append("cloned")
    elif entry.name != plan.name or entry.template or entry.pool:
        kept = folder / RECORD
        raise Refused(
            f"error: VMID {vmid}, which {kept} keeps, holds {entry.name or 'a VM'}, not the control VM {plan.name}"
            f" outside every pool: nothing was changed. Remove {kept} where no control VM was made, and run control"
            " again"
        )
    config = admin.config(plan.node, vmid)
    if config.name != plan.name or config.template:
        raise Refused(f"error: VMID {vmid} is not the control VM {plan.name}: nothing was changed")
    changes = wanted(plan, config.values, public)
    if changes:
        outside.configure(admin, plan.node, vmid, changes, config.digest)
        did.append("configured")
    if admin.current(plan.node, vmid).status != "running":
        admin.follow(outside.start(admin, plan.node, vmid))
        did.append("started")
    until = clock() + most
    while not outside.ping(admin, plan.node, vmid):
        if clock() >= until:
            raise Refused(f"error: the control VM {plan.name}'s guest agent did not answer within {most:g} s")
        sleep(PING_EVERY)
    fingerprint = pinned(folder, plan.ip, outside.read_file(admin, plan.node, vmid, HOST_KEY))
    return Made(vmid, fingerprint, tuple(did))


def prepared(folder: Path, plan: Plan, next_id: Callable[[], int]) -> int:
    """The VMID the control VM takes: the record's, else a free one, recorded before anything is made. Refused where
    the record is for another name or node."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    said = recorded(folder)
    if said is not None:
        if (said.get("name"), said.get("node")) != (plan.name, plan.node):
            raise Refused(
                f"error: {folder / RECORD} is control's record of {said.get('name')} on {said.get('node')}, not"
                f" {plan.name} on {plan.node}: nothing was made"
            )
        return int(said["vmid"])
    vmid = next_id()
    _record(folder, plan, vmid)
    return vmid


def _refused(sentence: str) -> int:
    import sys

    print(f"error: {one_line(sentence, None).removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


def control(run: Any, **values: object) -> int:
    """control's handler (words.py's row) at a computer whose fleet names no controller: the plan from the current
    host's settings, then, under the fleet's lock, the administrator's login and the yes asked at the terminal, and the
    control VM made (§16.11). The exit status."""
    import sys

    from .. import runs
    from ..fleet import hosts, opened, overrides, paths
    from ..hosts import model
    from ..runs import ask, textlog

    if values.get("retire") is True:
        return _refused(UNBUILT)
    environ = dict(os.environ)
    try:
        address, gateway, nameserver, name, tpm = given(values)
    except Refused as refusal:
        return _refused(str(refusal))
    if ask.terminal() is None:
        return _refused(NO_TERMINAL)
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        reached = hosts.reach(hosts.Layout(home, environ), model.Request(host="", names=()))
        settings = overrides.resolve(home, reached.host.name, {}, environ=environ)
        url, pinned_to, through = opened.reaching(reached.fields, reached.anchor, settings, environ)
    except (paths.Refused, hosts.Refused, overrides.Refused, opened.Refused, ValueError) as error:
        return _refused(str(error))
    template = settings["proxmox_template_vmid"].value
    plan = Plan(
        node=str(settings["proxmox_node"].value),
        template=int(str(template)),
        pool=str(settings["proxmox_pool"].value),
        storage=str(settings["proxmox_storage"].value),
        name=name,
        address=address,
        gateway=gateway,
        nameserver=nameserver,
        tpm=tpm,
    )
    folder = state.folder(home)
    said: list[str] = []

    async def body(ctx: Context) -> int:
        import asyncio

        from ..engine import init as engine_init
        from ..engine import init_api
        from ..pve.answers import ProxmoxError
        from ..vendors.transport import TransportError

        asking = engine_init._Asking(ctx)
        login = await init_api._signed_in(asking, url, pinned_to, through, reached.fields.address)
        if login is None:
            said.append(LEFT)
            return EXITS["refused"]
        try:
            vmid = await asyncio.to_thread(prepared, folder, plan, login.admin.next_id)
            question = "\n".join([*lines(plan, vmid), "Make it? (yes/no)"])
            if await ask.ask(ctx, question, "no", ("yes", "no")) != "yes":
                said.append(LEFT)
                return EXITS["refused"]
            public = await asyncio.to_thread(bootstrap_key, folder)
            done = await asyncio.to_thread(made, login.admin, plan, folder, vmid, public=public)
        except Refused as refusal:
            said.append(str(refusal))
            return EXITS["failed"]
        except (ProxmoxError, TransportError) as error:
            said.append(f"error: {one_line(str(error), 300)}: what was made stays, and control run again goes on")
            return EXITS["failed"]
        finally:
            login.admin.close()
            del login
        again = Line("control", {"address": address, "gateway": gateway}, host_flag="")
        filled = {"name": plan.name, "vmid": done.vmid, "address": plan.ip, "folder": folder, "line": again}
        said.append(printer.said(HANDED, filled))
        return EXITS["done"]

    draft = runs.Draft(
        paths.jobs_dir(home),
        "control",
        line("control", values, refused=True, host_flag=""),
        reached.host.name,
        [],
        {"kind": "terminal"},
        True,
        values=values,
        logs=textlog.logs(home, run),
    )
    try:
        status = runs.run(draft, body)
    except Refused as refusal:
        return _refused(str(refusal))
    for each in said:
        print(each, file=sys.stderr if status else sys.stdout)
    return status
