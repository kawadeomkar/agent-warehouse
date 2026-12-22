"""control --retire's acts at this computer on its own folders (card L63, §16.11): imported, the hand-back (a control
VM's export sealed to this computer's key to the controller's saves, the store's identity wrapped for that key) read
into the fleet's vault over the home that holds the fleet, each VM's host key it carries filed where none is and one
that differs refused before anything is written; standalone, the retired controller's client folder gone."""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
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
    "Imported the hand-back {file}: {count} of the fleet's secrets sealed in this computer's vault {vault}, to {key};"
    " {filed}."
)
FILED: Final = "{count} VM(s)' host keys filed in {file} where it filed none, {already} filed there already"
UNHANDED: Final = (
    "error: {file} is no hand-back this computer opens ({why}): nothing was imported, and {retire} run again asks the"
    " controller for it again"
)
UNRECORDED: Final = "error: {record} is not there, so no fleet's home takes the hand-back: nothing was imported"
DIFFERS: Final = (
    "error: the hand-back files another host key for {identity} than {file} does, which this computer checks every"
    " login to it against: nothing was imported. A changed key is your decision: once you know which is the VM's, take"
    " the line out of {file} or keep it, and run {retire} again"
)
UNWRITTEN: Final = "error: {why}: nothing more was imported, and {retire} run again imports it again"
STANDALONE: Final = (
    "This computer is the fleet's alone again: the retired controller's client folder {folder} is gone, its key to the"
    " controller's saves with it, so a control VM's export collected here opens nowhere now."
)
AGENTS_LEFT: Final = (
    " The agents' server registered here gives its runs the retired controller's agent device {devices}, which every"
    " run now leaves aside: {mcp} registers it again without one."
)
MADE_KEY: Final = "its key made at {place}"
KEPT_KEY: Final = "its key {place}"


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


def opened(data: bytes, key: Any) -> tuple[dict[str, Secret], dict[str, str]]:
    """The hand-back data opened with key, this computer's to the controller's saves: the secrets of its store that are
    the fleet's vault's (fleet/secrets.py's closed list), opened with the store's identity its wrap gives, and each VM's
    host key by its identity (export.vm_host_keys). Unhanded where it is no control VM's export, carries no wrap or
    none that key opens, or its store does not open with it. Writes nothing."""
    from claude_vm.control.keys import store
    from claude_vm.fleet import export, sealed, secrets
    from claude_vm.secret import Secret

    try:
        members, _ = export.read_digested(data, [Secret(str(key))], lambda: None)
    except export.Refused as refused:
        raise Unhanded(str(refused).removeprefix("error: ").partition(": nothing is read")[0]) from None
    if export.manifest_of(members).get("mode") != export.CONTROLLER:
        raise Unhanded("it is a fleet's export, which init --import reads, not a control VM's hand-back")
    wrap = members.get(export.KEYS_IDENTITY)
    if wrap is None:
        raise Unhanded(f"it carries no {export.KEYS_IDENTITY}, the store's identity wrapped for this computer")
    pyrage = sealed.age()
    try:
        identity = pyrage.x25519.Identity.from_str(pyrage.decrypt(wrap, [key]).decode("ascii").strip())
    except (pyrage.DecryptError, pyrage.IdentityError, UnicodeDecodeError, TypeError):
        raise Unhanded(f"its {export.KEYS_IDENTITY} does not open to an age key with this computer's key") from None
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

    return {entry: value for entry, value in kept.items() if vaults(entry)}, hosts


def _unlike(hosts: Mapping[str, str]) -> str | None:
    """The first identity of hosts this computer's known-hosts file files another key of the same kind for, else None:
    as hostkeys.file would refuse it, read before anything is written."""
    from claude_vm.ssh import hostkeys, runner

    for identity, text in sorted(hosts.items()):
        key = hostkeys.parse(text)
        filed = hostkeys.kept(runner.KNOWN_HOSTS, identity)
        family = hostkeys._family(key.type)
        if key not in filed and any(hostkeys._family(each.type) == family for each in filed):
            return identity
    return None


def _filed(home: Home, key: Secret, hosts: Mapping[str, str]) -> int:
    """Each of hosts kept in the vault at home under its identity and filed in this computer's known-hosts file where
    none is: how many were filed. hostkeys.Changed where one of its kind filed there differs."""
    from claude_vm.fleet import paths, sealed
    from claude_vm.ssh import hostkeys, runner

    filed = 0
    for identity, text in sorted(hosts.items()):
        sealed.keep_host_keys(home, key, identity, [text])
        if hostkeys.file(runner.KNOWN_HOSTS, identity, hostkeys.parse(text), paths.state(home)):
            filed += 1
    return filed


def imported(home: Home, controller: str, path: Path, environ: Mapping[str, str]) -> str:
    """retire.Over's imported for home, whose client folder holds controller's: the hand-back at path opened with this
    computer's key to the controller's saves (opened), each host key it carries compared with this computer's file
    first; then the fleet's vault, made where none is (and its key, where none is), each secret of the hand-back's
    written over its own, each host key kept in the vault and filed where none is. retire.Refused, said, where not."""
    from claude_vm.control.client import saves, state
    from claude_vm.fleet import importing, sealed, vaultkey
    from claude_vm.fleet import record as records
    from claude_vm.runs.whole import HOLD
    from claude_vm.ssh import hostkeys, runner

    record = records.path(home)
    named = {"file": path, "retire": retire.RETIRE}
    held = records.read(home)
    if held is None:
        raise retire.Refused(UNRECORDED.format(record=record))
    try:
        key = saves.identity(state.read(state.folder(home), controller))
        if key is None:
            raise Unhanded(f"no {saves.KEY} is in {state.folder(home)}")
        secrets_, hosts = opened(_read(path), key)
    except (state.Unenrolled, saves.Failed) as error:
        raise retire.Refused(printer.said(UNHANDED, {**named, "why": one_line(str(error), 300)})) from None
    except Unhanded as unhanded:
        raise retire.Refused(printer.said(UNHANDED, {**named, "why": str(unhanded)})) from None
    unlike = _unlike(hosts)
    if unlike is not None:
        raise retire.Refused(printer.said(DIFFERS, {**named, "identity": unlike, "file": runner.KNOWN_HOSTS}))
    try:
        own, place = importing.own_key(home, environ)
        made = own is None
        if own is None:
            with HOLD:
                own = vaultkey.make_key(place, undone=True)
        if not os.path.lexists(sealed.path(home)):
            sealed.create(home, own)
        current = sealed.read(home, own) or {}
        sealed.write(home, own, {**current, **secrets_}, expect=current)
        filed = _filed(home, own, hosts)
    except (importing.Refused, sealed.Refused, hostkeys.Refused, OSError) as error:
        why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
        raise retire.Refused(printer.said(UNWRITTEN, {**named, "why": why})) from None
    except hostkeys.Changed as changed:
        unlike_now = {**named, "identity": changed.identity, "file": runner.KNOWN_HOSTS}
        raise retire.Refused(printer.said(DIFFERS, unlike_now)) from None
    said_key = (MADE_KEY if made else KEPT_KEY).format(place=place)
    said_filed = FILED.format(count=filed, already=len(hosts) - filed, file=runner.KNOWN_HOSTS)
    return IMPORTED.format(file=path, count=len(secrets_), vault=sealed.path(home), key=said_key, filed=said_filed)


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
