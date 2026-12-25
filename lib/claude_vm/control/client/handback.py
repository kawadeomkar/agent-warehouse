"""control --retire's acts at this computer on its own folders (card L63, §16.11): imported, the hand-back (a control
VM's export sealed to this computer's key to the controller's saves, the store's identity wrapped for that key), or for
init --import --take-over the controller's last export, its store opened by the passphrase (card L25d), read into the
fleet's vault over the home that holds the fleet, each VM's host key it carries filed where none is and one that
differs refused before anything is written; standalone, the retired controller's client folder gone."""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import retire
from claude_vm.schema import printer
from claude_vm.schema.words import Line
from claude_vm.text import one_line, plain_text

if TYPE_CHECKING:
    from claude_vm.fleet.paths import Home
    from claude_vm.secret import Secret

IMPORTED: Final = (
    "Imported {what} {file}: {count} of the fleet's secrets sealed in this computer's vault {vault}, to {key}; {filed}."
)
HAND_BACK: Final = "the hand-back"
EXPORT: Final = "the export"
FILED: Final = "{count} VM(s)' host keys filed in {file} where it filed none, {already} filed there already"
TAKEN_OUT: Final = " Taken out of the vault, as the hand-back holds them no longer (the controller's doing): {names}."
LEFT_ASIDE: Final = (
    " Left aside, this computer's pin kept as the refusal before said: the hand-back's host key for {identities}."
)
UNHANDED: Final = (
    "error: {file} is no hand-back this computer opens ({why}): nothing was imported, and {retire} run again asks the"
    " controller for it again"
)
UNEXPORTED: Final = (
    "error: {file} is no export of the controller's that this computer and the passphrase open ({why}): nothing was"
    " imported; {retire} run again with the controller's last export this computer collected and the store's"
    " passphrase takes it"
)
UNRECORDED: Final = "error: {record} is not there, so no fleet's home takes the hand-back: nothing was imported"
DIFFERS: Final = (
    "error: the hand-back files another host key than this computer pins, which every login to the VM is checked"
    " against, for {count} VM(s): {each}: nothing was imported. A VM's host key is never replaced, so this computer"
    " keeps its pins: look into each at its VM (one whose key did change is made again, under a new identity), then"
    " run {retire} again, which goes on with these keys left aside"
)
DIFFER: Final = "{identity}, the hand-back's {offered} where {where} pins {pinned}"
UNKEYED: Final = (
    "error: {vault} is there, and no key to it is found ({place}, or client.yml's vault_key_file): nothing was"
    " imported; put its key back there and run {retire} again"
)
UNREAD: Final = "error: {why}: nothing was imported, and {retire} run again imports it"
UNWRITTEN: Final = "error: {why}: nothing more was imported, and {retire} run again imports it again"
UNFILED: Final = (
    "error: the hand-back's secrets were written to {vault}, and the host key of {identity} was neither filed nor kept"
    " in it: {file} files another for it now, filed since the import compared it; look into it at the VM, then run"
    " {retire} again"
)
STANDALONE: Final = (
    "This computer is the fleet's alone again: the retired controller's client folder {folder} is gone, its key to the"
    " controller's saves with it, so a controller's export collected here opens only with the recovery key now."
)
AGENTS_LEFT: Final = (
    " The agents' server registered here gives its runs the retired controller's agent device {devices}, which every"
    " run now leaves aside: {mcp} registers it again without one."
)
DIFFERED: Final = "differed"
TAKEN: Final = "taken_out"
MADE_KEY: Final = "its key made at {place}"
KEPT_KEY: Final = "its key {place}"


SEALED_BY_PASSPHRASE: Final = (
    "it is sealed with a passphrase, as the fleet's own export {control} writes before its hand-over is, where a"
    " controller's export is sealed to this computer's key to its saves: {sync} collects the controller's last one"
    " into control_export_dir"
)


def sealed_by_passphrase() -> str:
    """SEALED_BY_PASSPHRASE with its two lines, control's and control sync's."""
    lines = {"control": Line("control", {}, host_flag=""), "sync": Line("control", {"word": "sync"}, host_flag="")}
    return printer.said(SEALED_BY_PASSPHRASE, lines)


class Unhanded(ValueError):
    """The hand-back cannot be imported: the sentence says why, never a secret."""


def _read(path: Path) -> bytes:
    """path's bytes, a control VM's export's bound at most (export.MOST_SOURCE); Unhanded where it is no plain file of
    that size or cannot be read."""
    import stat

    from claude_vm.fleet import export

    try:
        with open(path, "rb", buffering=0) as stream:
            seen = os.fstat(stream.fileno())
            if not stat.S_ISREG(seen.st_mode) or seen.st_size > export.MOST_SOURCE:
                raise Unhanded("it is no plain file of an export's size")
            return stream.read(export.MOST_SOURCE + 1)
    except OSError as error:
        raise Unhanded(f"it cannot be read: {plain_text(error.strerror or type(error).__name__)}") from None


def opened(
    data: bytes, key: Any, passphrase: Secret | None = None, controller: str = ""
) -> tuple[dict[str, Secret], dict[str, str], str, str]:
    """The hand-back data opened with key, this computer's to the controller's saves: its store's secrets that are the
    vault's (fleet/secrets.py), opened by its wrap or, given passphrase, by its passphrase slot once its fleet.json
    names controller (restore.fleet_of, card L25d), each VM's host key, the digest of what it opened (store.handed,
    ruling 694) and its machines.yml's text, "" where none (review 729's M2). Unhanded where it is no control VM's
    export (SEALED_BY_PASSPHRASE: a passphrase seals it), neither opens its store, or its machines.yml is no UTF-8."""
    from claude_vm.control import restore
    from claude_vm.control.keys import store
    from claude_vm.fleet import export, secrets
    from claude_vm.secret import Secret

    def asked() -> None:
        raise Unhanded(sealed_by_passphrase())

    try:
        members, _ = export.read_digested(data, [Secret(str(key))], asked)
    except export.Refused as refused:
        raise Unhanded(str(refused).removeprefix("error: ").partition(": nothing is read")[0]) from None
    if export.manifest_of(members).get("mode") != export.CONTROLLER:
        raise Unhanded("it is a fleet's export, which init --import reads, not a control VM's hand-back")
    if passphrase is not None:
        folder = {name: data for name, data in members.items() if export.folder_member(name)}
        try:
            restore.fleet_of(folder, controller)
        except restore.Refused as refused:
            raise Unhanded(str(refused).removeprefix("error: ").removesuffix(f", so {restore.NOTHING}")) from None
    identity = _identity(members, key) if passphrase is None else _unlocked(members, passphrase)
    try:
        kept = store.exported_secrets(members[export.KEYS_STORE], identity)
        hosts = export.vm_host_keys(members)
    except (store.Unreadable, export.Refused) as error:
        raise Unhanded(one_line(str(error), 300).removeprefix("error: ").partition(": nothing is read")[0]) from None

    def vaults(entry: str) -> bool:
        try:
            secrets.parsed(entry)
        except secrets.Refused:
            return False
        return True

    try:
        listed = (export.folder_machines(members) or b"").decode("utf-8")
    except UnicodeDecodeError:
        raise Unhanded("its machines list is no UTF-8 text") from None
    digest = store.handed(members[export.KEYS_STORE], hosts)
    return {entry: value for entry, value in kept.items() if vaults(entry)}, hosts, digest, listed


def _identity(members: Mapping[str, bytes], key: Any) -> Any:
    """The store's identity the hand-back's wrap (KEYS_IDENTITY) opens to with key; Unhanded where none."""
    from claude_vm.fleet import export, sealed

    wrap = members.get(export.KEYS_IDENTITY)
    if wrap is None:
        raise Unhanded(f"it carries no {export.KEYS_IDENTITY}, the store's identity wrapped for this computer")
    pyrage = sealed.age()
    try:
        return pyrage.x25519.Identity.from_str(pyrage.decrypt(wrap, [key]).decode("ascii").strip())
    except (pyrage.DecryptError, pyrage.IdentityError, UnicodeDecodeError, TypeError):
        raise Unhanded(f"its {export.KEYS_IDENTITY} does not open to an age key with this computer's key") from None


def _unlocked(members: Mapping[str, bytes], passphrase: Secret) -> Any:
    """The store's identity its passphrase slot opens to with passphrase (store.exported_identity); Unhanded where
    none."""
    from claude_vm.control.keys import store
    from claude_vm.control.service.api import Refused
    from claude_vm.fleet import export

    try:
        identity = store.exported_identity(members[export.KEYS_STORE], passphrase)
    except store.Unreadable as unreadable:
        raise Unhanded(one_line(str(unreadable), 300)) from None
    except Refused:
        raise Unhanded("its passphrase's slot asks more work than this computer gives it") from None
    if identity is None:
        raise Unhanded("the passphrase given does not open its store")
    return identity


def _shown(keys: Sequence[Any]) -> str:
    """keys, host keys' texts or hostkeys.Key, by their types and fingerprints."""
    from claude_vm.ssh import hostkeys

    each = [hostkeys.parse(key) if isinstance(key, str) else key for key in keys]
    return ", ".join(f"{key.type} {key.fingerprint}" for key in each)


def _pinned(
    hosts: Mapping[str, str], vaulted: Mapping[str, Sequence[str]], named: Mapping[str, object]
) -> tuple[dict[str, dict[str, str]], set[str]]:
    """Each of hosts whose key this computer's known-hosts file, or the vault (vaulted), pins another for under its
    identity, whatever its type, by identity as DIFFER fills it; and the identities left aside: those whose key a
    refusal named before (named, retire.json's), the same key, this computer's pin kept."""
    from claude_vm.ssh import hostkeys, runner

    differs: dict[str, dict[str, str]] = {}
    aside: set[str] = set()
    for identity, text in sorted(hosts.items()):
        key, filed, kept = hostkeys.parse(text), hostkeys.kept(runner.KNOWN_HOSTS, identity), vaulted.get(identity, ())
        unfiled, unkept = bool(filed) and key not in filed, bool(kept) and text not in kept
        if not (unfiled or unkept):
            continue
        if named.get(identity) == text:
            aside.add(identity)
            continue
        pinned, where = (_shown(filed), f"the file {runner.KNOWN_HOSTS}") if unfiled else (_shown(kept), "the vault")
        differs[identity] = {"identity": identity, "offered": _shown([key]), "pinned": pinned, "where": where}
    return differs, aside


def _filed(home: Home, key: Secret, hosts: Mapping[str, str]) -> int:
    """Each of hosts filed in this computer's known-hosts file where it files none under its identity, then kept in
    the vault at home where it holds none: how many were filed. hostkeys.Changed, before the vault keeps it, where the
    file files another key under it now."""
    from claude_vm.fleet import paths, sealed
    from claude_vm.ssh import hostkeys, runner

    filed = 0
    for identity, text in sorted(hosts.items()):
        offered, there = hostkeys.parse(text), hostkeys.kept(runner.KNOWN_HOSTS, identity)
        if there and offered not in there:
            raise hostkeys.Changed(runner.KNOWN_HOSTS, identity, there, offered)
        if not there:
            hostkeys.file(runner.KNOWN_HOSTS, identity, offered, paths.state(home))
            filed += 1
        sealed.keep_host_keys(home, key, identity, [text])
    return filed


def imported(
    home: Home,
    controller: str,
    path: Path,
    environ: Mapping[str, str],
    *,
    passphrase: Secret | None = None,
    again: Line = retire.RETIRE,
) -> retire.Imported:
    """retire.Over's imported for home and controller: the hand-back at path, or the export by passphrase (card L25d),
    opened (opened), its host keys held to this computer's pins (_pinned); then the vault, made where none is, holding
    its secrets alone (those taken out kept first, TAKEN), each key filed where none is: what it says and the digest of
    what it opened, with the export's machines.yml. retire.Refused, said with again as the line run again, where not."""
    from claude_vm.control.client import saves, state
    from claude_vm.fleet import importing, sealed, vaultkey
    from claude_vm.fleet import record as records
    from claude_vm.runs.whole import HOLD
    from claude_vm.ssh import hostkeys, runner

    record = records.path(home)
    named = {"file": path, "retire": again}
    unhanded = UNHANDED if passphrase is None else UNEXPORTED
    held = records.read(home)
    if held is None:
        raise retire.Refused(UNRECORDED.format(record=record))
    try:
        key = saves.identity(state.read(state.folder(home), controller))
        if key is None:
            raise Unhanded(f"no {saves.KEY} is in {state.folder(home)}")
        secrets_, hosts, digest, listed = opened(_read(path), key, passphrase, controller)
    except (state.Unenrolled, saves.Failed) as error:
        raise retire.Refused(printer.said(unhanded, {**named, "why": one_line(str(error), 300)})) from None
    except Unhanded as refusal:
        raise retire.Refused(printer.said(unhanded, {**named, "why": str(refusal)})) from None
    vault = sealed.path(home)
    try:
        own, place = importing.own_key(home, environ)
        there = os.path.lexists(vault)
        if own is None and there:
            raise retire.Refused(printer.said(UNKEYED, {**named, "vault": vault, "place": place}))
        vaulted = dict(sealed.host_keys(home, own)) if own is not None and there else {}
        current = (sealed.read(home, own) or {}) if own is not None and there else {}
    except (importing.Refused, sealed.Refused, OSError) as error:
        why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
        raise retire.Refused(printer.said(UNREAD, {**named, "why": why})) from None
    told = retire._kept(home, controller)
    differed, taken_out = told.get(DIFFERED), told.get(TAKEN)
    refused = differed if isinstance(differed, dict) else {}
    try:
        differs, aside = _pinned(hosts, vaulted, refused)
    except hostkeys.Refused as error:
        why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
        raise retire.Refused(printer.said(UNREAD, {**named, "why": why})) from None
    if differs:
        retire._keep(home, controller, **{DIFFERED: {**refused, **{each: hosts[each] for each in differs}}})
        each = "; ".join(DIFFER.format(**differs[identity]) for identity in sorted(differs))
        raise retire.Refused(printer.said(DIFFERS, {**named, "count": len(differs), "each": each}))
    taken = {identity: text for identity, text in hosts.items() if identity not in aside}
    earlier = taken_out if isinstance(taken_out, list) else []
    removed = sorted({*map(str, earlier), *current} - set(secrets_))
    if removed:
        retire._keep(home, controller, **{TAKEN: removed})
    try:
        made = own is None
        if own is None:
            with HOLD:
                own = vaultkey.make_key(place, undone=True)
        if not os.path.lexists(vault):
            sealed.create(home, own)
        sealed.write(home, own, secrets_, expect=current)
        filed = _filed(home, own, taken)
    except (importing.Refused, sealed.Refused, hostkeys.Refused, OSError) as error:
        why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
        raise retire.Refused(printer.said(UNWRITTEN, {**named, "why": why})) from None
    except hostkeys.Changed as changed:
        unfiled = {**named, "vault": vault, "identity": changed.identity, "file": runner.KNOWN_HOSTS}
        raise retire.Refused(printer.said(UNFILED, unfiled)) from None
    said_key = (MADE_KEY if made else KEPT_KEY).format(place=place)
    said_filed = FILED.format(count=filed, already=len(taken) - filed, file=runner.KNOWN_HOSTS)
    what = HAND_BACK if passphrase is None else EXPORT
    said = IMPORTED.format(what=what, file=path, count=len(secrets_), vault=vault, key=said_key, filed=said_filed)
    if removed:
        said += TAKEN_OUT.format(names=", ".join(removed))
    if aside:
        said += LEFT_ASIDE.format(identities=", ".join(sorted(aside)))
    return retire.Imported(said, digest, listed)


def standalone(home: Home) -> str:
    """retire.Over's standalone: the client folder this computer holds of the retired controller removed whole, the last
    step: what is said, with the agent devices the agents' server may still be registered with."""
    from claude_vm.control.client import state

    folder = state.folder(home)
    agents = folder / state.AGENTS
    devices = sorted(name for name in (os.listdir(agents) if agents.is_dir() else ()) if state.DEVICE.fullmatch(name))
    if os.path.lexists(folder):
        shutil.rmtree(folder)
    said = STANDALONE.format(folder=folder)
    if devices:
        said += printer.said(AGENTS_LEFT, {"devices": ", ".join(devices), "mcp": Line("mcp")})
    return said
