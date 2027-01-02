"""The hand-over's steps as root on the control VM (L18c, L18f, L18h, L18i, L19c;
docs/architecture/engine/12-handover.md §16.12): one step a run, `python -I -m claude_vm.control.handover <step>` from
the release current names, its request one JSON object on standard input, every secret in it, and its answer one JSON
line, ok and said, on standard output. Each step reads what is there before it acts, so a run that stopped is run again;
no secret it is given is written or put on a command line."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names
from claude_vm.control.keys import slots
from claude_vm.control.service.api import Refused
from claude_vm.text import one_line

if TYPE_CHECKING:
    import subprocess

STORE: Final = "store"
TAILNET: Final = "tailnet"
COMPUTER: Final = "computer"
PASSKEY: Final = "passkey"
APPROVERS: Final = "approvers"
SAVES: Final = "saves"
NAME: Final = "name"
HAND: Final = "hand"
RESTORE: Final = "restore"
IMPORT: Final = "import"
STEPS: Final = (STORE, TAILNET, COMPUTER, NAME, PASSKEY, APPROVERS, SAVES, HAND, RESTORE, IMPORT)
PEER: Final = '"${SSH_CONNECTION%% *}"'
REQUEST_MOST: Final = 65_536
TAILSCALE: Final = ("tailscale",)
EXPIRED: Final = ("usermod", "--expiredate", "1", names.BOOTSTRAP)
KEY_FILES: Final = ("authorized_keys", "authorized_keys2")
RULES: Final = (Path(names.BOOTSTRAP_RULE), Path("/etc/sudoers.d/90-cloud-init-users"))
ACCOUNT: Final = names.BOOTSTRAP.encode()
CLOUD_INIT_HEADING: Final = b"# User rules for " + ACCOUNT
NAMED_LEFT: Final = (
    "{path} names the bootstrap account in a line the hand-over does not take out ({line}): the file was left as it"
    " was; take the account out of it there, and run control again."
)
NAMING: Final = re.compile(rb"(?<![A-Za-z0-9_.$-])" + re.escape(ACCOUNT) + rb"(?![A-Za-z0-9_.$-])")
VISUDO: Final = ("visudo", "-cf")
SSHD: Final = "/usr/sbin/sshd"
SSHD_ASKS: Final = (SSHD, "-T", "-C", f"user={names.BOOTSTRAP},host=localhost,addr=127.0.0.1")
RUNNING: Final = "Running"
UNSETTLED: Final = ("NoState", "Starting")
KEYLESS: Final = "NeedsLogin"
SETTLE_MOST: Final = 30.0
PAUSE: Final = 1.0
HTTPS: Final = 443
JOIN_MOST: Final = 120.0
CALL_MOST: Final = 30.0
STORE_FIELDS: Final = frozenset({"passphrase", "machine", "secrets"})
RESTORE_FIELDS: Final = STORE_FIELDS | {
    "digest",
    "seq",
    "hash",
    "document",
    "store",
    "device",
    "controller",
    "computer",
    "fleet",
    "hosts",
}
SYSTEMCTL: Final = ("systemctl",)
IMPORTED: Final = "imported"
REKEYED: Final = "rekeyed"
DONE: Final = "done"
NAMED: Final = re.compile(r"[0-9a-f]{64}")
SERVICE_MOST: Final = 120.0
UNRESTORED: Final = "The restore's request is not of its form: nothing was done."
IMPORT_FIELDS: Final = frozenset({"digest", "export", "passphrase", "controller"})
FLEET_IMPORTED: Final = "fleet-imported"
FLEET_RESTORED: Final = "fleet-restored"
STAGING: Final = ".fleet-importing"
UNIMPORTED: Final = "The import's request is not of its form: nothing was done."
UNSEALED: Final = "The controller has not imported the export yet, and no passphrase of the export's was given."
OTHER_FLEET: Final = (
    "The service's state folder holds the fleet {here}, and the export is the fleet {there}'s: nothing was imported."
)
UNFILED: Final = "The key holder keeps another host key for {machine} than the export's: nothing more was imported."
OTHER_STORE: Final = (
    "The control VM's key holder keeps a store that is not this export's: nothing was imported. A controller is"
    " rebuilt on a control VM made for it."
)
UNLOADED: Final = "The key holder did not load the export's store after its restart: nothing more was done."
UNREAD_STORE: Final = "The service's store at {path} is not read ({why}): nothing was replaced, so run control again."
TAILNET_FIELDS: Final = frozenset({"key", "hostname", "https"})
FREED: Final = "name"
COMPUTER_FIELDS: Final = frozenset({"device", "key"})
KEY_MOST: Final = 1024
API_MOST: Final = 60.0
FIRST: Final = "device.first"
LINK: Final = "enrol.link"
SIGNERS: Final = "enrol.signers"
KEEP: Final = "saves.keep"
UNRECOVERED: Final = f"{KEEP}.recovery"
PASSKEY_FIELDS: Final = frozenset({"device", "node"})
APPROVERS_FIELDS: Final = frozenset({"device", "approvers", "seconds"})
SAVES_FIELDS: Final = frozenset({"computer", "recovery", "device"})
NAME_FIELDS: Final = frozenset({"name", "agents", "address"})
HAND_FIELDS: Final = frozenset({"name", "address"})
APPROVERS_MOST: Final = 2
WAIT_MOST: Final = 240
ENROLS: Final = (
    "control enrols the computer it runs at from that computer's own node, so put it on the tailnet as yourself"
)
UNNODED: Final = (
    f"The computer's connection came from {{peer}}, which is no person's tailnet node: {ENROLS}, and run control again."
)
UNNODED_HERE: Final = (
    f"this computer's Tailscale {{why}}, so it is no person's tailnet node: {ENROLS} (your own login, never a tagged"
    " key), and run control again: this run made nothing"
)
UNWHOIS: Final = "tailscale whois did not say which node {peer} is: run control again."
UNOPENED: Final = (
    "The passphrase given does not open the store this control VM keeps: give the one it was made with, and run control"
    " again."
)
WAITS: Final = "The key holder takes no passphrase for {seconds} s after the last that failed: run control again then."
BUSY: Final = (
    "The key holder was too busy to try the passphrase, and counted no wrong one: run control again in a minute."
)
UNTAGGED: Final = (
    "The control VM joined the tailnet as no tagged node, so it was logged out again: make a single-use key that is"
    " tagged and pre-authorised (the guide, A control VM), and run control again with it."
)
UNJOINED: Final = (
    "The control VM is on the tailnet as {joined}, a node this run did not join, which is {how}, so it was left on the"
    " tailnet as it is: where it is the controller's from a run that stopped, log it out there (sudo tailscale"
    " logout), then run control again with a single-use key that is tagged and pre-authorised (the guide, A control"
    " VM)."
)
UNSERVED: Final = "Tailscale Serve did not take the page's socket: {why}"
UNFREED: Final = (
    "The control VM joined the tailnet as {joined}, not as {name}, which a device of the tailnet still holds, so it is"
    " logged out again: remove the old controller's device in the tailnet's admin console, then run control again with"
    " a new key."
)
HELD: Final = "The control VM's Tailscale is {state}, so no key was asked: {way}"
HELD_WAYS: Final = MappingProxyType(
    {
        "Stopped": "it has a login and is stopped; start it there (tailscale up), and run control again.",
        "NeedsMachineAuth": "its device waits to be approved in the tailnet's admin console; approve it, and run"
        " control again.",
        "NeedsLogin": "it has a node key, a login that ended; a key is never given to a node with a login, so log it"
        " out there (tailscale logout), and run control again.",
        "NoState": "its daemon did not settle in 30 s; see to tailscaled there, and run control again.",
    }
)
UNHELD_WAY: Final = "the hand-over joins only a node with no login; see to it there, and run control again."
GIVEN: Final = "The key was given to tailscale up, and the control VM's Tailscale is {state}: {way}"
UNTAKEN_WAY: Final = "it took no login from the key; make another single-use key, and run control again with it."
STATELESS: Final = "tailscale status names no state of the control VM's Tailscale: nothing was asked."

type Ask = Callable[[str, Mapping[str, str]], object]
type Run = Callable[..., subprocess.CompletedProcess[bytes]]


class Unhanded(Exception):
    """A step stopped, said in one sentence that holds nothing it was given."""


def stored(
    request: Mapping[str, Any], ask: Ask = slots.asked, make: Callable[[], str] = slots.make, slot: str = names.SLOT_KEY
) -> dict[str, object]:
    """Step 5's store: made with its passphrase slot where none is, else opened by that passphrase; its machine slot
    made where asked and none is; the key holder's keys (keys.make: the fleet key, the probe key and the hop's) made
    where it keeps none; then each secret put. The answer: whether the store was made, the machine slot's key, and the
    three keys' public lines."""
    passphrase, machine, secrets = _store_request(request)
    status = _asked(ask, "status", {})
    made = not (isinstance(status, Mapping) and status.get("made") is True)
    if made:
        _asked(ask, "slot.add", {"slot": "passphrase", "secret": passphrase})
    else:
        _opened(ask, passphrase)
    key, public = _filled(ask, make, slot, machine, secrets)
    said = "made with its passphrase" if made else "opened by its passphrase"
    slotted = f", its machine slot sealed to {key}" if key else ", with no machine slot"
    return {
        "ok": True,
        "said": f"The key holder's store is {said}{slotted}, and keeps the fleet key and {len(secrets)} tokens.",
        "made": made,
        "slot": key,
        "public": public,
    }


def _filled(
    ask: Ask, make: Callable[[], str], slot: str, machine: bool, secrets: Mapping[str, str]
) -> tuple[str | None, object]:
    """The store opened: its machine slot made where asked and none is, the two keys made where it keeps none, each
    secret put; the machine slot's key and the two keys' public lines."""
    try:
        key = None if slots.recorded(slot) == slots.NONE else slots.recorded(slot)
    except ValueError:
        raise Unhanded("The machine slot's record names no key this code knows: nothing more was done.") from None
    if machine and key is None:
        try:
            key = make()
        except slots.Unmade as unmade:
            raise Unhanded(f"The machine slot was not made: {unmade}") from None
    keys = _asked(ask, "keys.make", {})
    public = keys.get("public") if isinstance(keys, Mapping) else None
    for entry, value in secrets.items():
        _asked(ask, "secret.put", {"name": entry, "value": value})
    return key, public


def restored(
    request: Mapping[str, Any],
    document: bytes,
    packed: bytes,
    fleet: bytes,
    ask: Ask = slots.asked,
    make: Callable[[], str] = slots.make,
    slot: str = names.SLOT_KEY,
    run: Run | None = None,
    keys_folder: Path = Path(names.KEYS_STATE),
) -> dict[str, object]:
    """The rebuild's store (card L24b): the export's key holder's document loaded where it keeps none, opened by the
    passphrase before the export's service store is read (review 609's M2) and re-keyed (card L74); then as stored;
    then that store checked, and the request's device and recipient against it (restore.kept_for, card L73); the
    service, stopped, given it cleared unless it keeps it already, the export's fleet's folder (card L78), its own ID
    (L72) and its VMs' host keys where none is filed (L90); then computer.keep; the tailnet step starts the service."""
    import subprocess

    from claude_vm.control import restore
    from claude_vm.control.keys import store as keys_store
    from claude_vm.control.service import store as service_stores
    from claude_vm.fleet import record

    passphrase, machine, secrets = _store_request({field: request.get(field) for field in STORE_FIELDS})
    digest, head, device, controller, computer, hosts, folder = _restore_request(request, document, packed, fleet)
    run = run or subprocess.run
    status = _asked(ask, "status", {})
    marker = keys_folder / IMPORTED
    if not (isinstance(status, Mapping) and status.get("made") is True):
        _written(marker, f"{digest}\n".encode())
        _written(keys_folder / keys_store.FILE, document, names.KEYS)
        _ran(run, [*SYSTEMCTL, "restart", names.KEYS_UNIT], b"", SERVICE_MOST, "systemctl restart")
        status = _asked(ask, "status", {})
        if not (isinstance(status, Mapping) and status.get("made") is True):
            raise Unhanded(UNLOADED)
    elif _read(marker) != digest:
        raise Unhanded(OTHER_STORE)
    _opened(ask, passphrase)
    released = _rekeyed(ask, passphrase, keys_folder / REKEYED, digest)
    key, public = _filled(ask, make, slot, machine, secrets)
    path = service_stores.PATH
    taken = _imported(path) == digest
    store = _unpacked(packed)
    try:
        restore.checked(store, head)
        restore.kept_for(store, device, computer)
        cleared = None if taken else restore.cleared(store, digest, int(time.time()), device, released=released)
    except restore.Refused as refused:
        raise Unhanded(f"{one_line(str(refused), 300).removeprefix('error: ')}.") from None
    del store
    if cleared is not None:
        _ran(run, [*SYSTEMCTL, "stop", names.SERVICE_UNIT], b"", SERVICE_MOST, "systemctl stop")
        path.with_name(f"{path.name}-journal").unlink(missing_ok=True)
        _state_folder(path.parent, names.SERVICE)
        _written(path, cleared, names.SERVICE)
    _fleet_written(path.parent, folder, keys_folder / FLEET_RESTORED, digest)
    _written(path.parent / record.SELF_FILE, f"{controller}\n".encode(), names.SERVICE)
    filed = sum(_kept_host(ask, machine, hosts[machine]) for machine in sorted(hosts))
    _asked(ask, "computer.keep", {"device": device, "recipient": computer})
    slotted = f", its machine slot sealed to {key}" if key else ", with no machine slot"
    vms = "the export's VM" if len(hosts) == 1 else f"each of the export's {len(hosts)} VMs"
    files = f"; the key holder files a host key for {vms}, {filed} filed now" if hosts else ""
    said = (
        f"The export's key holder's store is opened by its passphrase{slotted}, and the service's store is the"
        f" export's{' already' if taken else ''}, its page sessions cleared and a review of every device owed, and"
        f" beside it the fleet's folder the controller held{files}; the key holder keeps this computer's key for the"
        " retire's hand-back; the service starts once the tailnet gives the controller its old name."
    )
    return {"ok": True, "said": said, "made": False, "slot": key, "public": public, "imported": not taken}


def imported(
    request: Mapping[str, Any],
    data: bytes,
    ask: Ask = slots.asked,
    root: Path = Path(names.SERVICE_STATE),
    keys_folder: Path = Path(names.KEYS_STATE),
    account: str | None = names.SERVICE,
) -> dict[str, object]:
    """The controller's import (card L19c): the export, data, opened by its passphrase through the base's reader
    (fleet/importing.py); its vault's secrets and the key holder's settings (_managed) put into its store, its VMs' host
    keys filed for the fleet key, never written here; its hops' keys kept (hopkeys.keep); its record naming the
    request's controller (card L66); its other files renamed into root's fleet folder, that controller's ID beside it
    (record.SELF_FILE), its digest kept (FLEET_IMPORTED). Answered asked where a passphrase is needed."""
    import hashlib
    import shutil

    from claude_vm import checks
    from claude_vm.fleet import importing, overrides, paths, record, sealed
    from claude_vm.secret import Secret

    digest, passphrase, controller = _import_request(request, data)
    if hashlib.sha256(data).hexdigest() != digest:
        raise Unhanded(UNIMPORTED)
    marker = keys_folder / FLEET_IMPORTED
    if _read(marker) == digest:
        return {"ok": True, "said": "The controller holds the export's fleet already.", "imported": False}
    if passphrase is None:
        return {"ok": True, "asked": True, "said": UNSEALED}
    home, where = paths.held(root), paths.held(root / STAGING)
    shutil.rmtree(where.root, ignore_errors=True)
    try:
        found = importing.opened(data, [], lambda: Secret(passphrase))
        importing._members_written(where, _vaultless(found.members))
        hops = _hops_kept(where, found.hops)
        staged = importing.held(where, found)
        number = staged.stores["vault"]
        record.write(where, _named(staged, controller))
        carried, host_keys = sealed.carried(found.members.get(sealed.FILE, b""), found.key, number)
        managed = _managed(where)
        _unmanaged(where)
        there = record.read(home) if paths.fleet_dir(home).exists() else None
    except (importing.Refused, sealed.Refused, record.Refused, overrides.Refused, OSError, ValueError) as error:
        shutil.rmtree(where.root, ignore_errors=True)
        why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
        raise Unhanded(f"{why}: nothing was imported.") from None
    if there is not None and there.fleet != found.fleet:
        shutil.rmtree(where.root, ignore_errors=True)
        raise Unhanded(OTHER_FLEET.format(here=there.fleet, there=found.fleet))
    for entry, value in sorted(carried.items()):
        _asked(ask, "secret.put", {"name": entry, "value": value.reveal()})
    for entry, text in sorted(managed.items()):
        _asked(ask, "secret.put", {"name": entry, "value": text})
    filed = sorted(machine for machine in host_keys if checks.HOST_KEY_ALIAS_RE.fullmatch(machine))
    for machine in filed:
        for key in host_keys[machine]:
            _filed(ask, machine, key)
    try:
        _owned(where.root, account)
        shutil.rmtree(paths.fleet_dir(home), ignore_errors=True)
        paths.fleet_dir(where).rename(paths.fleet_dir(home))
        shutil.rmtree(where.root, ignore_errors=True)
    except (OSError, KeyError) as error:
        raise Unhanded(f"The export's files were not put in {root}: {type(error).__name__}.") from None
    _written(root / record.SELF_FILE, f"{controller}\n".encode(), account)
    _written(marker, f"{digest}\n".encode())
    return {"ok": True, "said": imported_said(found.fleet, len(carried), len(filed), hops), "imported": True}


def imported_said(fleet: str, secrets: int, vms: int, hops: int) -> str:
    """What the import step says of fleet: its files, then each count that is not nought, singular or plural by it."""
    parts = ["its files in the service's state folder"]
    parts += [f"{secrets} {'secret' if secrets == 1 else 'secrets'} in the key holder's store"] if secrets else []
    vm, host = ("VM's" if vms == 1 else "VMs'"), ("host's" if hops == 1 else "hosts'")
    parts += [f"{vms} {vm} host keys filed for the fleet key"] if vms else []
    parts += [f"{hops} {host} hop keys kept"] if hops else []
    listed = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    return f"The controller imported the fleet {fleet}: {listed}."


def _fleet_written(
    root: Path, members: Mapping[str, bytes], marker: Path, digest: str, account: str | None = names.SERVICE
) -> None:
    """members, the export's fleet's folder (card L78), staged beside root's fleet folder and renamed in place of it
    whole, the service's (account), then marker naming digest; nothing where marker names it already."""
    import shutil

    from claude_vm.fleet import export, importing, paths

    if _read(marker) == digest:
        return
    home, where = paths.held(root), paths.held(root / STAGING)
    shutil.rmtree(where.root, ignore_errors=True)
    try:
        importing._members_written(where, members)
        if export.HOP_KEYS in members:
            _written(paths.fleet_dir(where) / export.HOP_KEYS, members[export.HOP_KEYS])
        _owned(where.root, account)
        shutil.rmtree(paths.fleet_dir(home), ignore_errors=True)
        paths.fleet_dir(where).rename(paths.fleet_dir(home))
        shutil.rmtree(where.root, ignore_errors=True)
    except (OSError, KeyError) as error:
        shutil.rmtree(where.root, ignore_errors=True)
        raise Unhanded(f"The export's fleet folder was not put in {root}: {type(error).__name__}.") from None
    _written(marker, f"{digest}\n".encode())


def _managed(where: Any) -> dict[str, str]:
    """The settings of the export's settings.yml the key holder keeps (keys/store.py's MANAGED), as JSON's compact
    text, by name; none where it sets none. ValueError for one that is no mapping or that its rule refuses."""
    from claude_vm.control.keys import store
    from claude_vm.fleet import overrides

    given = overrides.read(where, None, environ={}).fleet.settings.get(store.MANAGED)
    if given is None:
        return {}
    try:
        text = json.dumps(given, separators=(",", ":"), sort_keys=True)
    except TypeError:
        text = ""
    if not isinstance(given, Mapping) or not store.SETTINGS.allows(text):
        raise ValueError(f"{store.MANAGED} in the export's settings.yml is not {store.SETTINGS.said}")
    return {store.MANAGED: text}


def _unmanaged(where: Any) -> None:
    """where's settings.yml written again with none of the settings the key holder keeps (keys/store.py's MANAGED),
    through the fleet's settings writer, and removed where it holds nothing else."""
    from claude_vm.control.keys import store
    from claude_vm.fleet import overrides

    held = overrides.read(where, None, environ={}).fleet
    if store.MANAGED not in held.settings:
        return
    overrides.unset(where, store.MANAGED, None, held.digest, environ={})
    if not held.path.read_bytes():
        held.path.unlink()


def _named(staged: Any, controller: str) -> Any:
    """staged, the export's record of the fleet, naming controller with no hand-over under way: the control VM's own
    record names that control VM (adoption.party_of's own, card L66)."""
    import dataclasses

    from claude_vm.fleet import record

    form = max(staged.format, record.CONTROLLED)
    return dataclasses.replace(staged, format=form, controller=controller, handing_over=None)


def _hops_kept(where: Any, member: bytes) -> int:
    """Each host's keys in the export's hop_keys member, `<host> <type> <base64>` a line, kept in where's fleet folder
    (hopkeys.keep, review 649's M1): the hosts kept. ValueError for a line that is not a host's key."""
    from claude_vm.fleet import hopkeys
    from claude_vm.ssh import hostkeys

    found: dict[str, list[hostkeys.Key]] = {}
    for line in member.decode("utf-8").splitlines():
        host, _, key = line.partition(" ")
        found.setdefault(host, []).append(hostkeys.parse(key))
    for host, keys in found.items():
        hopkeys.keep(where, host, keys)
    return len(found)


def _vaultless(members: Mapping[str, bytes]) -> dict[str, bytes]:
    """members but the vault, which the controller never writes (a function of its own: test_aw_back_edges.py)."""
    from claude_vm.fleet import sealed

    return {name: kept for name, kept in members.items() if name != sealed.FILE}


def _filed(ask: Ask, machine: str, key: str) -> None:
    try:
        ask("host.file", {"host": machine, "key": key})
    except Refused as refused:
        if refused.code == "host.differs":
            raise Unhanded(UNFILED.format(machine=machine)) from None
        raise Unhanded(_refusal("key holder", "host.file", refused)) from None
    except (OSError, ValueError) as error:
        raise Unhanded(f"The key holder was not reached ({type(error).__name__}).") from None


def _kept_host(ask: Ask, machine: str, key: str) -> bool:
    """key filed for machine where the key holder files none for it, another it files left as it is (card L90): whether
    it was filed now."""
    try:
        answer = ask("host.file", {"host": machine, "key": key})
    except Refused as refused:
        if refused.code == "host.differs":
            return False
        raise Unhanded(_refusal("key holder", "host.file", refused)) from None
    except (OSError, ValueError) as error:
        raise Unhanded(f"The key holder was not reached ({type(error).__name__}).") from None
    return isinstance(answer, Mapping) and answer.get("filed") is True


def _owned(folder: Path, account: str | None) -> None:
    """folder and everything in it given to account, where one is named and this is root."""
    import os
    import pwd

    if account is None or os.geteuid() != 0:
        return
    owner = pwd.getpwnam(account)
    for top, dirs, files in os.walk(folder):
        for each in (top, *(os.path.join(top, name) for name in (*dirs, *files))):
            os.lchown(each, owner.pw_uid, owner.pw_gid)


def _import_request(request: Mapping[str, Any], data: bytes) -> tuple[str, str | None, str]:
    import re

    from claude_vm.fleet.secrets import KINDS
    from claude_vm.schema import patterns

    digest, passphrase, controller = request.get("digest"), request.get("passphrase"), request.get("controller")
    if set(request) != IMPORT_FIELDS or request.get("export") != len(data):
        raise Unhanded(UNIMPORTED)
    if not (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise Unhanded(UNIMPORTED)
    if passphrase is not None and not (isinstance(passphrase, str) and KINDS["password"].allows(passphrase)):
        raise Unhanded(UNIMPORTED)
    if not (isinstance(controller, str) and patterns.full("fleet_id", controller)):
        raise Unhanded(UNIMPORTED)
    return digest, passphrase, controller


def _restore_request(
    request: Mapping[str, Any], document: bytes, packed: bytes, fleet: bytes
) -> tuple[str, tuple[int, str], str, str, str, dict[str, str], dict[str, bytes]]:
    import re

    from claude_vm.control import restore
    from claude_vm.control.job.verbs import RECIPIENT
    from claude_vm.control.service import keyfiles
    from claude_vm.fleet import export
    from claude_vm.schema import patterns

    digest, seq, hashed = (request.get(field) for field in ("digest", "seq", "hash"))
    if (
        set(request) != RESTORE_FIELDS
        or request.get("document") != len(document)
        or request.get("store") != len(packed)
        or request.get("fleet") != len(fleet)
    ):
        raise Unhanded(UNRESTORED)
    if not (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise Unhanded(UNRESTORED)
    if type(seq) is not int or seq < 0 or not (isinstance(hashed, str) and re.fullmatch(r"[0-9a-f]{64}", hashed)):
        raise Unhanded(UNRESTORED)
    device, controller, computer = (request.get(field) for field in ("device", "controller", "computer"))
    if not (isinstance(device, str) and keyfiles.DEVICE.fullmatch(device)):
        raise Unhanded(UNRESTORED)
    if not (isinstance(controller, str) and patterns.full("fleet_id", controller)):
        raise Unhanded(UNRESTORED)
    if not (isinstance(computer, str) and RECIPIENT.fullmatch(computer)):
        raise Unhanded(UNRESTORED)
    hosts = request.get("hosts")
    if not (isinstance(hosts, dict) and all(isinstance(key, str) for key in hosts.values())):
        raise Unhanded(UNRESTORED)
    try:
        export.vm_host_keys_member(hosts)
    except ValueError:
        raise Unhanded(UNRESTORED) from None
    try:
        folder = export.folder_read(fleet)
        restore.fleet_of(folder, controller)
    except (export.Refused, restore.Refused) as refused:
        raise Unhanded(f"{one_line(str(refused), 300).removeprefix('error: ')}.") from None
    return digest, (seq, hashed), device, controller, computer, hosts, folder


def _unpacked(packed: bytes) -> bytearray:
    from claude_vm.fleet import export

    try:
        return export.store_of({export.SERVICE_STORE: packed})
    except export.Refused as refused:
        raise Unhanded(f"{one_line(str(refused), 300).removeprefix('error: ')}.") from None


def _imported(path: Path) -> str | None:
    """The export's digest the service's store at path keeps (restore.IMPORTED), None where there is none or it keeps
    none; Unhanded where it cannot be read, busy or not a store, which is never taken for none (review 615's L1)."""
    import sqlite3

    from claude_vm.control import restore

    if not path.exists():
        return None
    try:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as error:
        raise Unhanded(UNREAD_STORE.format(path=path, why=one_line(str(error), 200))) from None
    try:
        found = connection.execute("SELECT value FROM settings WHERE name = ?", (restore.IMPORTED,)).fetchone()
    except sqlite3.Error as error:
        raise Unhanded(UNREAD_STORE.format(path=path, why=one_line(str(error), 200))) from None
    finally:
        connection.close()
    return None if found is None else str(found[0])


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None


def _state_folder(folder: Path, account: str) -> None:
    """folder made where it is not, as the unit's StateDirectory= makes it at the service's first start: 0700, owned by
    account where this is root, in the folder the role made above it; Unhanded, nothing left, where it cannot be."""
    import contextlib
    import os
    import pwd

    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        return
    except OSError as error:
        raise Unhanded(f"{folder}, the service's state folder, was not made: {type(error).__name__}.") from None
    try:
        if os.geteuid() == 0:
            owner = pwd.getpwnam(account)
            os.chown(folder, owner.pw_uid, owner.pw_gid)
        os.chmod(folder, 0o700)
    except (OSError, KeyError) as error:
        with contextlib.suppress(OSError):
            folder.rmdir()
        raise Unhanded(f"{folder}, the service's state folder, was not made: {type(error).__name__}.") from None


def _written(path: Path, data: bytes, account: str | None = None) -> None:
    """data written at path whole, by a rename, 0600, owned by account where one is named and this is root; Unhanded
    where it cannot be."""
    import os
    import pwd

    scratch = path.with_name(f".{path.name}.restoring")
    try:
        scratch.unlink(missing_ok=True)
        handle = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            if account is not None and os.geteuid() == 0:
                owner = pwd.getpwnam(account)
                os.fchown(handle, owner.pw_uid, owner.pw_gid)
            _wrote(handle, data)
        finally:
            os.close(handle)
        os.replace(scratch, path)
    except (OSError, KeyError) as error:
        raise Unhanded(f"{path} was not written: {type(error).__name__}.") from None


def _wrote(handle: int, data: bytes) -> None:
    import os

    view = memoryview(data)
    while view:
        view = view[os.write(handle, view) :]
    os.fsync(handle)


def _store_request(request: Mapping[str, Any]) -> tuple[str, bool, dict[str, str]]:
    from claude_vm.fleet.secrets import KINDS

    passphrase, machine, secrets = (request.get(field) for field in ("passphrase", "machine", "secrets"))
    if set(request) != STORE_FIELDS or not isinstance(passphrase, str) or not KINDS["password"].allows(passphrase):
        raise Unhanded("The store's request is not of its form: nothing was done.")
    if type(machine) is not bool or not isinstance(secrets, dict):
        raise Unhanded("The store's request is not of its form: nothing was done.")
    if not all(isinstance(name, str) and isinstance(value, str) for name, value in secrets.items()):
        raise Unhanded("The store's request is not of its form: nothing was done.")
    return passphrase, machine, secrets


def _rekeyed(ask: Ask, passphrase: str, marker: Path, digest: str) -> str | None:
    """The export's store re-keyed by root once for the rebuild of digest, before the machine slot is made (§16.12's
    rule 5): the name of the identity it held, written in marker beside digest before the re-key and marked DONE after,
    so a rebuild run again re-keys only where it is not and keeps the name the first run read; None where unknown."""
    kept = (_read(marker) or "").split()
    if kept[:1] == [digest] and len(kept) in (2, 3):
        named = kept[1] if NAMED.fullmatch(kept[1]) else None
        if kept[2:] == [DONE]:
            return named
    else:
        status = _asked(ask, "status", {})
        before = status.get("identity") if isinstance(status, Mapping) else None
        named = before if isinstance(before, str) and NAMED.fullmatch(before) else None
        _written(marker, f"{digest} {named or '-'}\n".encode())
    _asked(ask, "rekey", {"secret": passphrase})
    _written(marker, f"{digest} {named or '-'} {DONE}\n".encode())
    return named


def _opened(ask: Ask, passphrase: str) -> None:
    try:
        ask("unlock", {"slot": "passphrase", "secret": passphrase})
    except Refused as refused:
        if refused.code == "unlock.refused":
            raise Unhanded(UNOPENED) from None
        if refused.code == "unlock.wait":
            raise Unhanded(WAITS.format(seconds=refused.facts.get("seconds", "some"))) from None
        if refused.code == "unlock.busy":
            raise Unhanded(BUSY) from None
        raise Unhanded(f"The key holder refused unlock: {refused.code}.") from None
    except (OSError, ValueError) as error:
        raise Unhanded(f"The key holder was not reached ({type(error).__name__}).") from None


def _asked(ask: Ask, method: str, params: Mapping[str, str], who: str = "key holder") -> Any:
    try:
        return ask(method, params)
    except Refused as refused:
        raise Unhanded(_refusal(who, method, refused)) from None
    except (OSError, ValueError) as error:
        raise Unhanded(f"The {who} was not reached ({type(error).__name__}).") from None


def joined(
    request: Mapping[str, Any], tailscale: Sequence[str] = TAILSCALE, run: Run | None = None
) -> dict[str, object]:
    """Step 6's tailnet, settled first: joined with the single-use key on tailscale's standard input from a settled
    NeedsLogin with no node key alone, as a tagged node (a rebuild's, FREED, as that full name, then the service
    started) or logged out; any other state refused (HELD, GIVEN), a node it did not join never logged out (UNJOINED);
    then Serve to the page's socket where https and it has none. The answer: joined, its name, stable node ID,
    addresses, whether Serve is on; or, from NeedsLogin with no key given, not joined, which asks for one."""
    import subprocess

    run = run or subprocess.run
    freed = request.get(FREED)
    key, hostname, https = _tailnet_request({field: value for field, value in request.items() if field != FREED})
    if FREED in request and not (isinstance(freed, str) and 0 < len(freed) <= 253):
        raise Unhanded("The tailnet's request is not of its form: nothing was done.")
    found = _settled(tailscale, run)
    joining = _state(found) != RUNNING
    if joining:
        if not _keyless(found):
            raise Unhanded(_held(found))
        if key is None:
            return {"ok": True, "joined": False, "said": "The control VM is not on the tailnet yet."}
        words = [*tailscale, "up", "--auth-key=file:/dev/stdin", f"--hostname={hostname}"]
        _ran(run, words, key.encode(), JOIN_MOST, "tailscale up")
        found = _settled(tailscale, run)
        if _state(found) != RUNNING:
            way = UNTAKEN_WAY if _keyless(found) else HELD_WAYS.get(_state(found), UNHELD_WAY)
            raise Unhanded(GIVEN.format(state=_state(found), way=way))
    node = _node(found)
    unfreed = isinstance(freed, str) and node["name"] != freed
    if not joining and (unfreed or not node["tags"]):
        how = f"not {freed}" if unfreed else "no tagged node"
        raise Unhanded(UNJOINED.format(joined=node["name"], how=how))
    if not node["tags"]:
        _ran(run, [*tailscale, "logout"], b"", CALL_MOST, "tailscale logout")
        raise Unhanded(UNTAGGED)
    if unfreed:
        _ran(run, [*tailscale, "logout"], b"", CALL_MOST, "tailscale logout")
        raise Unhanded(UNFREED.format(joined=node["name"], name=freed))
    if isinstance(freed, str):
        _ran(run, [*SYSTEMCTL, "start", names.SERVICE_UNIT], b"", SERVICE_MOST, "systemctl start")
    served = https and _served(tailscale, run, str(node["name"]))
    if https and not served:
        mount = f"unix:{names.PAGE_SOCKET}"
        _ran(run, [*tailscale, "serve", "--bg", f"--https={HTTPS}", mount], b"", CALL_MOST, "tailscale serve")
        served = _served(tailscale, run, str(node["name"]))
        if not served:
            raise Unhanded(UNSERVED.format(why=f"serve status names no {node['name']}:{HTTPS}."))
    said = f"The control VM is on the tailnet as {node['name']}" + (", the page served there." if served else ".")
    return {"ok": True, "joined": True, "served": served, "said": said, **node}


def enrolled(
    request: Mapping[str, Any],
    peer: str,
    tailscale: Sequence[str] = TAILSCALE,
    run: Run | None = None,
    ask: Ask | None = None,
) -> dict[str, object]:
    """Step 7's computer (card L18f): the tailnet node peer, the address the bootstrap's SSH came from, is by tailscale
    whois, a person's node alone; then root's device.first writes the computer's row, its device name, key and node.
    The answer: the device, its node and its key's fingerprint."""
    import subprocess

    from claude_vm.control.service.page import guard

    run = run or subprocess.run
    device, key = _computer_request(request)
    try:
        address = str(ipaddress.ip_address(peer))
    except ValueError:
        raise Unhanded("The connection's address is no IP address: nothing was done.") from None
    words = [*tailscale, "whois", "--json", address]
    try:
        done = run(words, input=b"", capture_output=True, timeout=CALL_MOST, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unhanded(f"tailscale whois did not run: {type(error).__name__}.") from None
    heard = guard.heard(done.returncode, done.stdout, done.stderr)
    if heard is None:
        raise Unhanded(UNWHOIS.format(peer=address))
    node = heard[0]
    if node is None:
        raise Unhanded(UNNODED.format(peer=address))
    found = _asked(ask or api_asked, FIRST, {"name": device, "node": node, "key": key}, "controller's service")
    fingerprint = found.get("fingerprint") if isinstance(found, Mapping) else None
    if not isinstance(fingerprint, str):
        raise Unhanded(f"The service answered {FIRST} out of its form.")
    said = f"This computer is the controller's device {device}, from its tailnet node {node}."
    return {"ok": True, "said": said, "device": device, "node": node, "fingerprint": fingerprint}


def _refusal(who: str, method: str, refused: Refused) -> str:
    if isinstance(refused, Said):
        facts = "".join(f"; {name}: {one_line(value, 300)}" for name, value in refused.facts.items())
        return f"The {who} refused {method}: {refused.sentence} ({refused.code}{facts})."
    return f"The {who} refused {method}: {refused.code}."


def linked(request: Mapping[str, Any], ask: Ask | None = None) -> dict[str, object]:
    """Step 8's first passkey (card L18h): where the device's passkey signs, that alone; else root's enrol.link for the
    device device.first wrote, from its node: its one-time link, comparison code and expiry."""
    asking = ask or api_asked
    device, node = _passkey_request(request)
    if device in _signers(asking):
        return {"ok": True, "signed": True, "said": f"The passkey of {device} is enrolled: it approves."}
    made = _asked(asking, LINK, {"name": device, "node": node}, "controller's service")
    made = made if isinstance(made, Mapping) else {}
    link, code, expires = (made.get(field) for field in ("link", "code", "expires_at"))
    if not (isinstance(link, str) and link.startswith("https://") and isinstance(code, str) and type(expires) is int):
        raise Unhanded(f"The service answered {LINK} out of its form.")
    said = f"A one-time link for the first passkey of {device} is made."
    return {"ok": True, "signed": False, "said": said, "link": link, "code": code, "expires_at": expires}


def waited(
    request: Mapping[str, Any],
    ask: Ask | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, object]:
    """Steps 8 and 9's wait (card L18h): the devices whose passkeys sign read PAUSE apart, for seconds at most, until
    the device is one and they are approvers at least; the answer: whether they are, and how many sign."""
    asking = ask or api_asked
    device, approvers, seconds = _approvers_request(request)
    until = clock() + seconds
    while True:
        signers = _signers(asking)
        done = device in signers and len(signers) >= approvers
        if done or clock() >= until:
            break
        sleep(PAUSE)
    among = f"{device} among them" if device in signers else f"{device} not among them yet"
    said = f"{len(signers)} device{'s' * (len(signers) != 1)} approve{'s' * (len(signers) == 1)}, {among}."
    return {"ok": True, "done": done, "signers": len(signers), "said": said}


def named(request: Mapping[str, Any], rename: Callable[..., Mapping[str, Any]] | None = None) -> dict[str, object]:
    """Step 7's name (card L18i): the release current names installed again by the updater's first under the control
    VM's full name on the tailnet, so that its page, its passkeys and its links answer there; the bridge and the address
    as step 4 gave them."""
    from claude_vm.control.updater import updater

    name, agents, address = _name_request(request)
    found = (rename or updater.renamed)(updater.Place(), name, agents, address)
    if found.get("ok") is not True:
        said = one_line(str(found.get("said")), 600)
        raise Unhanded(f"The updater did not install the release under the name {name}: {said}")
    return {"ok": True, "said": f"The controller answers as {name}: {one_line(str(found['said']), 300)}"}


def hand(
    request: Mapping[str, Any],
    bridge: Callable[..., Mapping[str, Any]] | None = None,
    place: Any = None,
    home: Path | None = None,
    run: Run | None = None,
    rules: Sequence[Path] = RULES,
    sshd: Callable[[], str] | None = None,
) -> dict[str, object]:
    """The last step (cards L18i, L83): unless marked handed over (place.handed), the release installed again with the
    LAN interface as the agents' bridge and no owner's interface (control --on's keeps both), then marked; then the
    bootstrap account closed whole: its sudo rule taken out of each of rules (unruled), its key files
    (key_paths of sshd's -T) removed and the account expired, so that this ssh is its last and a run again is refused by
    the key (§16.12; the updater's closed finishes the key and the expiry)."""
    import os
    import pwd
    import subprocess

    from claude_vm.control.updater import updater

    if set(request) != HAND_FIELDS:
        raise Unhanded("The hand-over's request is not of its form: nothing was done.")
    name, _, address = _name_request({**request, "agents": "agents0"})
    where, waited = place or updater.Place(), ""
    if not os.path.lexists(where.handed):
        found = (bridge or updater.bridged)(where, name, address)
        if found.get("ok") is not True:
            raise Unhanded(f"The updater did not hand the controller over: {one_line(str(found.get('said')), 600)}")
        waited = f"{one_line(found['waited'], 100)} " if isinstance(found.get("waited"), str) else ""
    ruled = [str(each) for each in rules if unruled(each, run or subprocess.run)]
    try:
        held = home or Path(pwd.getpwnam(names.BOOTSTRAP).pw_dir)
        for each in key_paths(held, (sshd or _sshd_said)()):
            each.unlink(missing_ok=True)
    except (KeyError, OSError) as error:
        raise Unhanded(f"The bootstrap account's key was not removed ({type(error).__name__}).") from None
    _ran(run or subprocess.run, EXPIRED, b"", CALL_MOST, "usermod")
    rule = f"its sudo rule removed from {' and '.join(ruled)}" if ruled else "no sudo rule of its left"
    said = f"The controller {name} is handed over: the agents' bridge named, the bootstrap account's keys removed,"
    return {"ok": True, "said": f"{waited}{said} {rule} and the account expired.", "handed": True}


def unruled(path: Path, run: Run) -> bool:
    """path without the bootstrap account's lines (its rules and cloud-init's heading of them): removed where no rule is
    left (a_rule), else put in place, its mode and owner kept, through a copy visudo -cf passed (card L83); whether a
    rule of its went. Unhanded where it cannot be, or a rule kept still names the account (review 721's L3), path as
    it was."""
    import os
    import stat

    try:
        seen = path.lstat()
        lines = path.read_bytes().splitlines(keepends=True) if stat.S_ISREG(seen.st_mode) else None
    except FileNotFoundError:
        return False
    except OSError as error:
        raise Unhanded(f"The bootstrap account's sudo rule in {path} was not read ({type(error).__name__}).") from None
    if lines is None:
        raise Unhanded(f"{path} is not a file, so the bootstrap account's sudo rule there was left.")
    kept = [line for line in lines if line.split()[:1] != [ACCOUNT] and line.strip() != CLOUD_INIT_HEADING]
    ruling = [line for line in kept if a_rule(line)]
    named = [line for line in ruling if NAMING.search(line)]
    if named:
        raise Unhanded(NAMED_LEFT.format(path=path, line=one_line(named[0].decode(errors="replace"), 200)))
    if kept == lines:
        return False
    ruled = len(lines) - len(kept) > sum(line.strip() == CLOUD_INIT_HEADING for line in lines)
    made = path.with_name(f".{path.name}.{os.getpid()}.{os.urandom(8).hex()}")
    try:
        if not ruling:
            path.unlink()
            return ruled
        handle = os.open(made, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o400)
        try:
            os.fchown(handle, seen.st_uid, seen.st_gid)
            os.fchmod(handle, seen.st_mode & 0o777)
            _wrote(handle, b"".join(kept))
        finally:
            os.close(handle)
        try:
            _ran(run, (*VISUDO, str(made)), b"", CALL_MOST, "visudo")
        except Unhanded as refused:
            raise Unhanded(f"The bootstrap account's sudo rule was left in {path}: {refused}") from None
        os.replace(made, path)
    except OSError as error:
        raise Unhanded(f"The bootstrap account's sudo rule was left in {path} ({type(error).__name__}).") from None
    finally:
        made.unlink(missing_ok=True)
    return ruled


def a_rule(line: bytes) -> bool:
    """Whether a sudoers line is more than a comment: not blank, and no # but one of a user ID (#1000) or an include
    (#include, #includedir), which sudoers(5) reads (review 721's L2)."""
    found = line.strip()
    return bool(found) and (found[:1] != b"#" or found[1:2].isdigit() or found.startswith(b"#include"))


def key_paths(home: Path, said: str) -> list[Path]:
    """Each key file of the bootstrap account in home: KEY_FILES, and each AuthorizedKeysFile said (sshd -T's) names
    there, its %%, %h and %u as sshd expands them (the one helper/account.py's exact wrote among them; review 692's L7);
    a word with another token, or out of home, left out."""
    import os

    rows = [line.split() for line in said.splitlines()]
    words = [word for row in rows if row[:1] == ["authorizedkeysfile"] for word in row[1:]]
    filled = {"%": "%", "h": str(home), "u": names.BOOTSTRAP}
    expanded = [re.sub("%(.)", lambda found: filled.get(found[1], "\0"), word) for word in words if word != "none"]
    named = [Path(os.path.normpath(home / word)) for word in expanded if "\0" not in word]
    kept = [home / ".ssh" / key for key in KEY_FILES]
    return list(dict.fromkeys([*kept, *(path for path in named if path.is_relative_to(home))]))


def _sshd_said() -> str:
    """What sshd -T prints for the bootstrap account's connection from loopback (SSHD_ASKS); "" where it cannot say."""
    import subprocess

    try:
        done = subprocess.run(SSHD_ASKS, capture_output=True, timeout=CALL_MOST, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.decode(errors="replace") if done.returncode == 0 else ""


def _name_request(request: Mapping[str, Any]) -> tuple[str, str, str]:
    from claude_vm.control.service.main import NAME as FULL_NAME
    from claude_vm.control.upkeep import INTERFACE

    name, agents, address = (request.get(field) for field in ("name", "agents", "address"))
    if set(request) != NAME_FIELDS or not all(isinstance(each, str) for each in (name, agents, address)):
        raise Unhanded("The name's request is not of its form: nothing was done.")
    try:
        ipaddress.IPv4Address(str(address))
    except ValueError:
        raise Unhanded("The name's request is not of its form: nothing was done.") from None
    if not (FULL_NAME.fullmatch(str(name)) and INTERFACE.fullmatch(str(agents))):
        raise Unhanded("The name's request is not of its form: nothing was done.")
    return str(name), str(agents), str(address)


def kept(request: Mapping[str, Any], ask: Ask | None = None, keys: Ask = slots.asked) -> dict[str, object]:
    """Step 10's saves (card L18h): root's saves.keep of the computer's recipient, with the recovery key's where one is
    given, then, once kept, the key holder's computer.keep of that recipient and the computer's device, all the
    hand-back's wrap is sealed to (§16.12); the answer: kept, saying how many recovery keys are kept, or not where this
    computer's is not kept and no recovery key was given (a set too full for a new pair refused before then)."""
    asking = ask or api_asked
    computer, recovery, device = _saves_request(request)
    params = {"computer": computer, **({"recovery": recovery} if recovery is not None else {})}
    try:
        found = asking(KEEP, params)
    except Refused as refused:
        if refused.code == UNRECOVERED and recovery is None:
            return {"ok": True, "kept": False, "said": "This computer's key to the saves is not kept yet."}
        raise Unhanded(_refusal("controller's service", KEEP, refused)) from None
    except (OSError, ValueError) as error:
        raise Unhanded(f"The controller's service was not reached ({type(error).__name__}).") from None
    changed = found.get("changed") if isinstance(found, Mapping) else None
    if not isinstance(changed, bool):
        raise Unhanded(f"The service answered {KEEP} out of its form.")
    recoveries = found.get("recoveries") if isinstance(found, Mapping) else None
    if type(recoveries) is not int or recoveries < 1:
        raise Unhanded(f"The service answered {KEEP} out of its form.")
    _asked(keys, "computer.keep", {"device": device, "recipient": computer})
    said = "The saves are sealed to this computer's key and the recovery key."
    if recoveries > 1 and changed:
        said = (
            "The saves are sealed to this computer's key and the new recovery key, and still to the"
            f" {recoveries - 1} recovery key{'s' * (recoveries != 2)} written down before, which still open them."
        )
    elif recoveries > 1:
        said = f"The saves are sealed to this computer's key and the {recoveries} recovery keys written down."
    return {"ok": True, "kept": True, "changed": changed, "said": said}


def _signers(ask: Ask) -> list[str]:
    found = _asked(ask, SIGNERS, {}, "controller's service")
    signers = found.get("signers") if isinstance(found, Mapping) else None
    if not (isinstance(signers, list) and all(isinstance(each, str) for each in signers)):
        raise Unhanded(f"The service answered {SIGNERS} out of its form.")
    return signers


def _passkey_request(request: Mapping[str, Any]) -> tuple[str, str]:
    from claude_vm.control.service.keyfiles import DEVICE
    from claude_vm.control.service.page.guard import STABLE_ID

    device, node = request.get("device"), request.get("node")
    if set(request) != PASSKEY_FIELDS or not (isinstance(device, str) and DEVICE.fullmatch(device)):
        raise Unhanded("The passkey's request is not of its form: nothing was done.")
    if not (isinstance(node, str) and STABLE_ID.fullmatch(node)):
        raise Unhanded("The passkey's request is not of its form: nothing was done.")
    return device, node


def _approvers_request(request: Mapping[str, Any]) -> tuple[str, int, int]:
    from claude_vm.control.service.keyfiles import DEVICE

    device, approvers, seconds = (request.get(field) for field in ("device", "approvers", "seconds"))
    whole = type(approvers) is int and type(seconds) is int and isinstance(device, str)
    if set(request) != APPROVERS_FIELDS or not whole or not DEVICE.fullmatch(str(device)):
        raise Unhanded("The wait's request is not of its form: nothing was done.")
    if not (1 <= int(approvers) <= APPROVERS_MOST and 0 <= int(seconds) <= WAIT_MOST):
        raise Unhanded("The wait's request is not of its form: nothing was done.")
    return str(device), int(approvers), int(seconds)


def _saves_request(request: Mapping[str, Any]) -> tuple[str, str | None, str]:
    from claude_vm.control.job.verbs import RECIPIENT
    from claude_vm.control.service.keyfiles import DEVICE

    computer, recovery, device = request.get("computer"), request.get("recovery"), request.get("device")
    if set(request) != SAVES_FIELDS or not (isinstance(computer, str) and RECIPIENT.fullmatch(computer)):
        raise Unhanded("The saves' request is not of its form: nothing was done.")
    if recovery is not None and not (isinstance(recovery, str) and RECIPIENT.fullmatch(recovery)):
        raise Unhanded("The saves' request is not of its form: nothing was done.")
    if not (isinstance(device, str) and DEVICE.fullmatch(device)):
        raise Unhanded("The saves' request is not of its form: nothing was done.")
    return computer, recovery, device


def _computer_request(request: Mapping[str, Any]) -> tuple[str, str]:
    from claude_vm.control.service.keyfiles import DEVICE

    device, key = request.get("device"), request.get("key")
    if set(request) != COMPUTER_FIELDS or not (isinstance(device, str) and DEVICE.fullmatch(device)):
        raise Unhanded("The computer's request is not of its form: nothing was done.")
    if not (isinstance(key, str) and 0 < len(key) <= KEY_MOST):
        raise Unhanded("The computer's request is not of its form: nothing was done.")
    return device, key


class Said(Refused):
    """A refusal the service answered: its code, its sentence and its string facts."""

    def __init__(self, code: str, sentence: str, **facts: str) -> None:
        super().__init__(code, **facts)
        self.sentence = sentence


def api_asked(method: str, params: Mapping[str, str], path: str = names.API_SOCKET, seconds: float = API_MOST) -> Any:
    """method's result, asked with params as root on the service's API socket at path; Said with the error's code,
    its sentence and its string facts."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as asking:
        asking.settimeout(seconds)
        asking.connect(path)
        asking.sendall(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": dict(params)}).encode() + b"\n"
        )
        with asking.makefile("rb") as answers:
            said = json.loads(answers.readline(REQUEST_MOST))
    error = said.get("error") if isinstance(said, dict) else None
    if isinstance(error, dict):
        data = error.get("data")
        data = data if isinstance(data, dict) else {}
        facts = {name: value for name, value in data.items() if name != "code" and isinstance(value, str)}
        raise Said(str(data.get("code") or "internal"), one_line(str(error.get("message") or ""), 300), **facts)
    if not (isinstance(said, dict) and "result" in said):
        raise ValueError(method)
    return said["result"]


def _state(found: Mapping[str, Any]) -> str:
    state = found.get("BackendState")
    if not (isinstance(state, str) and state):
        raise Unhanded(STATELESS)
    return state


def _keyless(found: Mapping[str, Any]) -> bool:
    return _state(found) == KEYLESS and found.get("HaveNodeKey") is not True


def _held(found: Mapping[str, Any]) -> str:
    return HELD.format(state=_state(found), way=HELD_WAYS.get(_state(found), UNHELD_WAY))


def _settled(tailscale: Sequence[str], run: Run) -> dict[str, Any]:
    """tailscale status read until it is neither NoState nor Starting, PAUSE apart, for SETTLE_MOST at most."""
    until = time.monotonic() + SETTLE_MOST
    found = _status(tailscale, run)
    while _state(found) in UNSETTLED and time.monotonic() < until:
        time.sleep(PAUSE)
        found = _status(tailscale, run)
    return found


def _tailnet_request(request: Mapping[str, Any]) -> tuple[str | None, str, bool]:
    from claude_vm.fleet.secrets import KINDS
    from claude_vm.pve.client import VM_NAME

    key, hostname, https = (request.get(field) for field in ("key", "hostname", "https"))
    if set(request) != TAILNET_FIELDS or type(https) is not bool:
        raise Unhanded("The tailnet's request is not of its form: nothing was done.")
    if not (isinstance(hostname, str) and VM_NAME.fullmatch(hostname)):
        raise Unhanded("The tailnet's request is not of its form: nothing was done.")
    if key is not None and not (isinstance(key, str) and KINDS["auth_key"].allows(key)):
        raise Unhanded("The key given is no Tailscale auth key: nothing was done.")
    return key, hostname, https


def _ran(run: Run, words: Sequence[str], given: bytes, most: float, what: str) -> bytes:
    import subprocess

    try:
        done = run(list(words), input=given, capture_output=True, timeout=most, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unhanded(f"{what} did not run: {type(error).__name__}.") from None
    if done.returncode != 0:
        said = done.stderr.decode(errors="replace").strip().splitlines()
        raise Unhanded(f"{what} ended with exit {done.returncode}: {said[-1][:300] if said else 'it said nothing'}.")
    return done.stdout


def _status(tailscale: Sequence[str], run: Run) -> dict[str, Any]:
    try:
        found = json.loads(_ran(run, [*tailscale, "status", "--json"], b"", CALL_MOST, "tailscale status"))
    except ValueError:
        found = None
    if not isinstance(found, dict):
        raise Unhanded("tailscale status said no status.")
    return found


def _node(found: Mapping[str, Any]) -> dict[str, object]:
    from claude_vm.control.service.page.guard import STABLE_ID

    own = found.get("Self")
    own = own if isinstance(own, dict) else {}
    name, node, addresses, tags = (own.get(field) for field in ("DNSName", "ID", "TailscaleIPs", "Tags"))
    if not (isinstance(name, str) and name.strip(".") and isinstance(node, str) and STABLE_ID.fullmatch(node)):
        raise Unhanded("tailscale status names no node of the control VM's own.")
    if not (isinstance(addresses, list) and all(isinstance(each, str) for each in addresses)):
        raise Unhanded("tailscale status names no address of the control VM's own.")
    listed = tags if isinstance(tags, list) and all(isinstance(each, str) for each in tags) else []
    return {"name": name.rstrip("."), "node": node, "addresses": addresses, "tags": listed}


def _served(tailscale: Sequence[str], run: Run, name: str) -> bool:
    try:
        found = json.loads(_ran(run, [*tailscale, "serve", "status", "--json"], b"", CALL_MOST, "tailscale serve"))
    except ValueError:
        return False
    web = found.get("Web") if isinstance(found, dict) else None
    return isinstance(web, dict) and f"{name}:{HTTPS}" in web


def _framed(given: Any) -> tuple[dict[str, Any] | None, bytes, bytes, bytes]:
    """The restore's request on given, a binary stream: its JSON line, then the document, the packed store and the
    fleet's folder's archive of the sizes it names, and nothing after; (None, ...) where it is not so."""
    from claude_vm.control.keys import store
    from claude_vm.fleet import export

    line = given.readline(REQUEST_MOST + 1)
    request = json.loads(line) if len(line) <= REQUEST_MOST and line.endswith(b"\n") else None
    named = ("document", "store", "fleet")
    sizes = tuple(request.get(each) for each in named) if isinstance(request, dict) else (None, None, None)
    bounds = (store.MOST, export.MOST_PACKED, export.MOST_TOTAL)
    if not all(type(size) is int and 0 < size <= most for size, most in zip(sizes, bounds, strict=True)):
        return None, b"", b"", b""
    document, packed, fleet = (given.read(size) for size in sizes)
    if (len(document), len(packed), len(fleet)) != sizes or given.read(1):
        return None, b"", b"", b""
    return request, document, packed, fleet


def _export_framed(given: Any) -> tuple[dict[str, Any] | None, bytes]:
    """The import's request on given, a binary stream: its JSON line, then the export of the size it names, and
    nothing after; (None, b"") where it is not so."""
    from claude_vm.fleet import importing

    line = given.readline(REQUEST_MOST + 1)
    request = json.loads(line) if len(line) <= REQUEST_MOST and line.endswith(b"\n") else None
    size = request.get("export") if isinstance(request, dict) else None
    if not (type(size) is int and 0 < size <= importing.MOST_IMPORTED):
        return None, b""
    data = given.read(size)
    if len(data) != size or given.read(1):
        return None, b""
    return request, data


def main(argv: Sequence[str] | None = None) -> int:
    """One step, its request read on standard input: 0 with its answer, 1 with a refusal's, a line each."""
    words = list(sys.argv[1:] if argv is None else argv)
    try:
        if words[:1] == [RESTORE]:
            request, document, packed, fleet = _framed(sys.stdin.buffer)
            if len(words) != 1 or request is None:
                raise Unhanded(UNRESTORED)
            answer = restored(request, document, packed, fleet)
            print(json.dumps(answer), flush=True)
            return 0
        if words[:1] == [IMPORT]:
            request, data = _export_framed(sys.stdin.buffer)
            if len(words) != 1 or request is None:
                raise Unhanded(UNIMPORTED)
            answer = imported(request, data)
            print(json.dumps(answer), flush=True)
            return 0 if answer["ok"] else 1
        raw = sys.stdin.buffer.read(REQUEST_MOST + 1)
        request = json.loads(raw) if len(raw) <= REQUEST_MOST else None
        if len(words) != 1 + (words[:1] == [COMPUTER]) or words[0] not in STEPS or not isinstance(request, dict):
            raise Unhanded(f"control's hand-over takes one of {', '.join(STEPS)} and one request: nothing was done.")
        steps: dict[str, Callable[[Mapping[str, Any]], dict[str, object]]] = {STORE: stored, TAILNET: joined}
        steps |= {NAME: named, PASSKEY: linked, APPROVERS: waited, SAVES: kept, HAND: hand}
        answer = enrolled(request, words[1]) if words[0] == COMPUTER else steps[words[0]](request)
    except Unhanded as unhanded:
        answer = {"ok": False, "said": str(unhanded)}
    except ValueError:
        answer = {"ok": False, "said": "The request is no JSON: nothing was done."}
    print(json.dumps(answer), flush=True)
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
